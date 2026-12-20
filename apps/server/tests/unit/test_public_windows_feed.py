"""Public Windows release feed and download card (F200/T140)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from twobrain_rec_server.public.downloads import installer_download_headers, is_installer_artifact
from twobrain_rec_server.public.templates import render_template
from twobrain_rec_server.public.windows_feed import WindowsRelease, load_windows_release

PACKAGE_SHA = "a" * 64


def _write_feed(
    directory: Path,
    *,
    version: str = "2026.12.08.1",
    appinstaller: str = "GRAF-Windows.appinstaller",
    package: str = "GRAF-Windows.msix",
    digest: str = PACKAGE_SHA,
    publisher: str = "CN=ИП Шишеня Ян Александрович, O=ИП Шишеня Ян Александрович, C=RU",
    extra: dict[str, object] | None = None,
    files: bool = True,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, object] = {
        "version": version,
        "appinstaller": appinstaller,
        "package": package,
        "package_sha256": digest,
        "publisher": publisher,
    }
    if extra:
        manifest.update(extra)
    if files:
        (directory / appinstaller).write_text("<AppInstaller />", encoding="utf-8")
        (directory / package).write_bytes(b"signed package")
    (directory / "release.json").write_text(json.dumps(manifest), encoding="utf-8")
    return directory


def test_missing_feed_leaves_the_card_planned(tmp_path: Path) -> None:
    assert load_windows_release(tmp_path / "windows") is None


def test_published_release_is_returned_with_its_public_url(tmp_path: Path) -> None:
    directory = _write_feed(tmp_path / "windows")

    release = load_windows_release(directory)

    assert release == WindowsRelease(
        version="2026.12.08.1",
        appinstaller="GRAF-Windows.appinstaller",
        package="GRAF-Windows.msix",
        package_sha256=PACKAGE_SHA,
        publisher="CN=ИП Шишеня Ян Александрович, O=ИП Шишеня Ян Александрович, C=RU",
    )
    assert release.appinstaller_url == "/static/public/downloads/windows/GRAF-Windows.appinstaller"


@pytest.mark.parametrize(
    "changes",
    [
        {"publisher": "CN=GRAF"},
        {"publisher": "  "},
        {"version": "2026.12.08"},
        {"version": "2026.12.08.70000"},
        {"version": "2026.12.08.²"},
        {"version": "2026.12.08.١٢"},
        {"digest": "A" * 64},
        {"digest": "abc"},
        {"appinstaller": "../GRAF-Windows.appinstaller"},
        {"appinstaller": "GRAF-Windows.msix"},
        {"package": "GRAF-Windows.appinstaller"},
        {"extra": {"notes": "unexpected"}},
    ],
)
def test_invalid_manifest_keeps_the_card_planned(tmp_path: Path, changes: dict[str, object]) -> None:
    directory = _write_feed(tmp_path / "windows", **changes)

    assert load_windows_release(directory) is None


def test_manifest_without_published_files_keeps_the_card_planned(tmp_path: Path) -> None:
    directory = _write_feed(tmp_path / "windows", files=False)

    assert load_windows_release(directory) is None


def test_artifact_replaced_by_symlink_is_rejected(tmp_path: Path) -> None:
    directory = _write_feed(tmp_path / "windows")
    package = directory / "GRAF-Windows.msix"
    target = tmp_path / "elsewhere.msix"
    target.write_bytes(b"signed package")
    package.unlink()
    package.symlink_to(target)

    assert load_windows_release(directory) is None


def test_artifact_removed_while_reading_keeps_the_card_planned(tmp_path: Path, monkeypatch) -> None:
    directory = _write_feed(tmp_path / "windows")
    real_lstat = os.lstat
    calls = {"msix": 0}

    def remove_then_lstat(path):  # noqa: ANN001 - test double for os.lstat
        if str(path).endswith("GRAF-Windows.msix") and calls["msix"] == 0:
            calls["msix"] += 1
            Path(path).unlink()
        return real_lstat(path)

    monkeypatch.setattr("twobrain_rec_server.public.windows_feed.os.lstat", remove_then_lstat)

    assert load_windows_release(directory) is None


def test_manifest_directory_instead_of_file_is_rejected(tmp_path: Path) -> None:
    directory = _write_feed(tmp_path / "windows")
    (directory / "release.json").unlink()
    (directory / "release.json").mkdir()

    assert load_windows_release(directory) is None


def test_manifest_symlink_is_not_followed(tmp_path: Path) -> None:
    directory = _write_feed(tmp_path / "windows")
    real = directory / "release.json"
    target = tmp_path / "elsewhere.json"
    target.write_text(real.read_text(encoding="utf-8"), encoding="utf-8")
    real.unlink()
    real.symlink_to(target)

    assert load_windows_release(directory) is None


def test_oversized_manifest_is_rejected(tmp_path: Path) -> None:
    directory = _write_feed(tmp_path / "windows")
    (directory / "release.json").write_text(
        json.dumps({"padding": "x" * 20_000}), encoding="utf-8"
    )

    assert load_windows_release(directory) is None


def test_download_page_keeps_the_planned_card_without_a_release() -> None:
    html = render_template(
        "public/download.html",
        page_title="Скачать GRAF для macOS",
        start_url="/login?next=/meetings",
        public_analytics={},
        canonical_url="https://rec.2brain.pro/download",
        social_title="Скачать GRAF",
        social_description="Приложение для записи и расшифровки встреч.",
    )

    assert 'data-platform-status="planned"' in html
    assert "Версии для Windows пока нет" in html
    assert "Скачать установщик GRAF для Windows" not in html


def test_download_page_offers_windows_only_for_a_published_release() -> None:
    release = WindowsRelease(
        version="2026.12.08.1",
        appinstaller="GRAF-Windows.appinstaller",
        package="GRAF-Windows.msix",
        package_sha256=PACKAGE_SHA,
        publisher="CN=ИП Шишеня Ян Александрович, O=ИП Шишеня Ян Александрович, C=RU",
    )

    html = render_template(
        "public/download.html",
        page_title="Скачать GRAF",
        start_url="/login?next=/meetings",
        public_analytics={},
        canonical_url="https://rec.2brain.pro/download",
        social_title="Скачать GRAF",
        social_description="Приложение для записи и расшифровки встреч.",
        windows_release=release,
    )

    assert 'data-platform="windows" data-platform-status="available"' in html
    assert 'href="/static/public/downloads/windows/GRAF-Windows.appinstaller"' in html
    assert "Скачать установщик GRAF для Windows" in html
    assert "2026.12.08.1" in html
    assert 'data-analytics-cta="download_page_installer"' in html
    assert 'data-platform="windows" data-platform-status="available"' in html
    assert "Сейчас доступны версии для macOS и Windows" in html


@pytest.mark.parametrize(
    ("path", "counted"),
    [
        ("downloads/windows/GRAF-Windows.msix", True),
        ("downloads/windows/GRAF-Windows.appinstaller", True),
        ("downloads/windows/Microsoft.WindowsAppRuntime.2.msix", True),
        ("downloads/windows/release.json", False),
        ("downloads/windows/notes.txt", False),
    ],
)
def test_windows_delivery_is_counted_only_for_installer_files(path: str, counted: bool) -> None:
    assert is_installer_artifact(path) is counted


@pytest.mark.parametrize(
    ("path", "headers"),
    [
        (
            "downloads/windows/GRAF-Windows.appinstaller",
            {"Content-Type": "application/appinstaller", "Content-Disposition": "attachment"},
        ),
        ("downloads/windows/GRAF-Windows.msix", {"Content-Type": "application/msix"}),
        ("downloads/windows/Microsoft.WindowsAppRuntime.2.msix", {"Content-Type": "application/msix"}),
        ("downloads/graf.pkg", {}),
        ("downloads/windows/release.json", {}),
    ],
)
def test_windows_installer_media_types_are_declared(path: str, headers: dict[str, str]) -> None:
    assert installer_download_headers(path) == headers


# --- Microsoft Store card (F200/T143) --------------------------------------

from twobrain_rec_server.public.windows_feed import (  # noqa: E402
    STORE_PRODUCT_ID,
    WindowsStoreRelease,
    load_windows_store_release,
)


def _write_store(directory: Path, payload: object) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "store.json").write_text(json.dumps(payload), encoding="utf-8")
    return directory


def _render_download(**context: object) -> str:
    return render_template(
        "public/download.html",
        page_title="Скачать GRAF",
        start_url="/login?next=/meetings",
        public_analytics={},
        canonical_url="https://rec.2brain.pro/download",
        social_title="Скачать GRAF",
        social_description="Приложение для записи и расшифровки встреч.",
        **context,
    )


def test_store_card_is_off_without_a_confirmation(tmp_path: Path) -> None:
    assert load_windows_store_release(tmp_path / "windows") is None

    html = _render_download()

    assert 'data-platform-status="planned"' in html
    assert "apps.microsoft.com" not in html


def test_confirmed_store_listing_is_returned(tmp_path: Path) -> None:
    directory = _write_store(tmp_path / "windows", {"store_id": STORE_PRODUCT_ID, "published": True})

    release = load_windows_store_release(directory)

    assert release == WindowsStoreRelease(store_id="9PLTQD4KRC8L")
    assert release.store_url == "https://apps.microsoft.com/detail/9PLTQD4KRC8L"


@pytest.mark.parametrize(
    "payload",
    [
        {"store_id": STORE_PRODUCT_ID, "published": False},
        {"store_id": STORE_PRODUCT_ID, "published": "true"},
        {"store_id": STORE_PRODUCT_ID, "published": 1},
        {"store_id": "9PLTQD4KRC8M", "published": True},
        {"store_id": "https://evil.example/app", "published": True},
        {"store_id": STORE_PRODUCT_ID},
        {"store_id": STORE_PRODUCT_ID, "published": True, "url": "https://evil.example"},
        ["not", "an", "object"],
    ],
)
def test_unconfirmed_or_foreign_store_manifest_keeps_the_card_off(
    tmp_path: Path, payload: object
) -> None:
    directory = _write_store(tmp_path / "windows", payload)

    assert load_windows_store_release(directory) is None


def test_store_manifest_symlink_is_rejected(tmp_path: Path) -> None:
    directory = tmp_path / "windows"
    directory.mkdir()
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps({"store_id": STORE_PRODUCT_ID, "published": True}), encoding="utf-8")
    (directory / "store.json").symlink_to(target)

    assert load_windows_store_release(directory) is None


def test_store_manifest_that_is_not_json_keeps_the_card_off(tmp_path: Path) -> None:
    directory = tmp_path / "windows"
    directory.mkdir()
    (directory / "store.json").write_text("{not json", encoding="utf-8")

    assert load_windows_store_release(directory) is None


def test_download_page_links_only_to_the_store_card_when_confirmed() -> None:
    html = _render_download(windows_store=WindowsStoreRelease(store_id=STORE_PRODUCT_ID))

    assert 'data-platform="windows" data-platform-status="available"' in html
    assert 'data-platform-channel="microsoft_store"' in html
    assert 'href="https://apps.microsoft.com/detail/9PLTQD4KRC8L"' in html
    assert "Открыть в Microsoft Store" in html
    assert 'href="https://get.microsoft.com/installer/download/9PLTQD4KRC8L?referrer=appbadge"' in html
    assert "Скачать для Windows" in html
    assert 'data-analytics-cta="download_page_installer"' in html
    assert ".appinstaller" not in html
    assert "Сейчас доступны версии для macOS и Windows" in html


def test_store_card_takes_precedence_over_the_direct_channel() -> None:
    release = WindowsRelease(
        version="2026.12.08.1",
        appinstaller="GRAF-Windows.appinstaller",
        package="GRAF-Windows.msix",
        package_sha256=PACKAGE_SHA,
        publisher="CN=ИП Шишеня Ян Александрович, O=ИП Шишеня Ян Александрович, C=RU",
    )

    html = _render_download(
        windows_release=release,
        windows_store=WindowsStoreRelease(store_id=STORE_PRODUCT_ID),
    )

    assert html.count('data-platform="windows"') == 1
    assert "apps.microsoft.com/detail/9PLTQD4KRC8L" in html
    assert "GRAF-Windows.appinstaller" not in html


def test_download_page_first_run_text_names_both_platforms_and_has_no_stale_signing_claim() -> None:
    html = _render_download(windows_store=WindowsStoreRelease(store_id=STORE_PRODUCT_ID))

    assert "на Windows запустите скачанный установщик" in html
    assert "первом запуске на Mac" in html
    # SignPath отказал, Windows подписывает Microsoft: старая формулировка вводила бы в заблуждение.
    assert "SignPath" not in html
    assert 'id="code-signing-policy"' in html


def test_platform_rows_keep_explicit_column_widths() -> None:
    """Регрессия: колонки строки платформы не должны сжиматься до букв.

    Из-за `overflow-wrap: anywhere` у main колонки `1fr` схлопывались, а длинная
    подсказка забирала всю ширину строки.
    """
    css = (
        Path(__file__).resolve().parents[2]
        / "src/twobrain_rec_server/public/static/public/landing.css"
    ).read_text(encoding="utf-8")

    assert "grid-template-columns: 1fr 1fr minmax(210px, auto)" not in css
    assert "minmax(180px, .8fr) minmax(0, 1.2fr) minmax(240px, 320px)" in css
    assert ".platform-download > * { min-width: 0; }" in css


def test_download_page_texts_follow_the_active_windows_channel() -> None:
    release = WindowsRelease(
        version="2026.12.08.1",
        appinstaller="GRAF-Windows.appinstaller",
        package="GRAF-Windows.msix",
        package_sha256=PACKAGE_SHA,
        publisher="CN=Издатель Тест, C=RU",
    )

    direct = _render_download(windows_release=release)
    assert "файл App Installer" in direct
    assert "подписан\n              издателем CN=Издатель Тест, C=RU" in direct
    assert "Microsoft Store" not in direct

    planned = _render_download()
    assert "Версии для Windows пока нет" in planned
    assert "Microsoft Store: Microsoft" not in planned


def test_store_installer_url_is_built_only_from_the_graf_store_id() -> None:
    release = WindowsStoreRelease(store_id=STORE_PRODUCT_ID)

    assert release.installer_url == (
        "https://get.microsoft.com/installer/download/9PLTQD4KRC8L?referrer=appbadge"
    )
    # Прямая ссылка на установщик ведёт только на хост Microsoft, а в аналитике
    # учитывается как скачивание установщика; ссылка на карточку — отдельная.
    html = _render_download(windows_store=release)
    assert html.count('data-analytics-target="installer_package"') == 2
    assert html.count("get.microsoft.com") == 1
