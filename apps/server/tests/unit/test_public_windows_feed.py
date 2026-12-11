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
        page_title="Скачать ГРАФ для macOS",
        start_url="/login?next=/meetings",
        public_analytics={},
        canonical_url="https://rec.2brain.pro/download",
        social_title="Скачать ГРАФ",
        social_description="Приложение для записи и расшифровки встреч.",
    )

    assert 'data-platform-status="planned"' in html
    assert "Готовим версию для Windows" in html
    assert "Скачать установщик ГРАФ для Windows" not in html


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
        page_title="Скачать ГРАФ",
        start_url="/login?next=/meetings",
        public_analytics={},
        canonical_url="https://rec.2brain.pro/download",
        social_title="Скачать ГРАФ",
        social_description="Приложение для записи и расшифровки встреч.",
        windows_release=release,
    )

    assert 'data-platform="windows" data-platform-status="available"' in html
    assert 'href="/static/public/downloads/windows/GRAF-Windows.appinstaller"' in html
    assert "Скачать установщик ГРАФ для Windows" in html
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
