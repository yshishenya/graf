"""Version and size of the macOS installer on the public download page (UI review D20)."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest

from twobrain_rec_server.public import macos_installer as installer_module
from twobrain_rec_server.public.macos_installer import (
    MacosInstaller,
    load_macos_installer,
    macos_installer_path,
)
from twobrain_rec_server.public.templates import render_template

BUNDLE_ID = "pro.2brain.graf"


def _distribution(version: str = "2026.12.13.1", *, bundle_id: str = BUNDLE_ID) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<installer-gui-script minSpecVersion="2">
    <title>GRAF</title>
    <pkg-ref id="pro.2brain.graf.desktop-app">
        <bundle-version>
            <bundle CFBundleShortVersionString="2.9.4" CFBundleVersion="2059" id="org.sparkle-project.Sparkle" path="Applications/GRAF.app/Contents/Frameworks/Sparkle.framework"/>
            <bundle CFBundleShortVersionString="{version}" CFBundleVersion="{version}" id="{bundle_id}" path="Applications/GRAF.app"/>
        </bundle-version>
    </pkg-ref>
</installer-gui-script>
"""


def _installer_bytes(
    distribution: str | bytes | None = None,
    *,
    style: str = "application/x-gzip",
    padding: int = 2_000,
    toc_tail: str = "",
) -> bytes:
    """Build a minimal xar archive shaped like a signed macOS installer package."""
    if distribution is None:
        distribution = _distribution()
    raw = distribution.encode() if isinstance(distribution, str) else distribution
    stored = zlib.compress(raw) if style == "application/x-gzip" else raw
    toc = (
        '<?xml version="1.0" encoding="UTF-8"?><xar><toc>'
        '<file id="1"><name>Payload</name><data><length>1</length><offset>0</offset>'
        '<size>1</size><encoding style="application/octet-stream"/></data></file>'
        f'<file id="2"><name>Distribution</name><data><length>{len(stored)}</length>'
        f'<offset>1</offset><size>{len(raw)}</size><encoding style="{style}"/></data></file>'
        f"{toc_tail}</toc></xar>"
    ).encode()
    compressed_toc = zlib.compress(toc)
    header = struct.pack(">4sHHQQI", b"xar!", 28, 1, len(compressed_toc), len(toc), 1)
    return header + compressed_toc + b"P" + stored + b"\0" * padding


def _write(tmp_path: Path, content: bytes, name: str = "graf.pkg") -> Path:
    path = tmp_path / name
    path.write_bytes(content)
    return path


def test_version_and_size_come_from_the_installer_file(tmp_path: Path) -> None:
    content = _installer_bytes()
    path = _write(tmp_path, content)

    release = load_macos_installer(path)

    assert release == MacosInstaller(version="2026.12.13.1", size_bytes=len(content))


def test_the_committed_installer_is_readable_by_the_parser() -> None:
    # The canonical installer is a real signed package: this guards the parser
    # against a format detail that a hand-built archive would not have.
    path = macos_installer_path()
    release = load_macos_installer(path)

    assert release is not None
    assert release.size_bytes == path.stat().st_size
    assert release.version.count(".") == 3


def test_a_replaced_file_is_read_again(tmp_path: Path) -> None:
    path = _write(tmp_path, _installer_bytes(_distribution("2026.12.13.1")))
    assert load_macos_installer(path).version == "2026.12.13.1"

    replacement = _installer_bytes(_distribution("2026.12.14.2"), padding=3_000)
    path.write_bytes(replacement)
    release = load_macos_installer(path)

    assert release == MacosInstaller(version="2026.12.14.2", size_bytes=len(replacement))


@pytest.mark.parametrize(
    ("size", "label"),
    [
        (999, "999 Б"),
        (1_500, "1,5 КБ"),
        (6_258_386, "6,3 МБ"),
        (10_661_944, "10,7 МБ"),
        (100_000_000, "100 МБ"),
        (1_300_000_000, "1,3 ГБ"),
    ],
)
def test_size_is_shown_in_decimal_units(size: int, label: str) -> None:
    assert MacosInstaller(version="2026.12.13.1", size_bytes=size).size_label == label


def test_missing_or_empty_file_gives_no_facts(tmp_path: Path) -> None:
    assert load_macos_installer(tmp_path / "graf.pkg") is None
    assert load_macos_installer(_write(tmp_path, b"")) is None


def test_symlink_and_directory_are_refused(tmp_path: Path) -> None:
    real = _write(tmp_path, _installer_bytes(), "real.pkg")
    link = tmp_path / "graf.pkg"
    link.symlink_to(real)
    directory = tmp_path / "folder"
    directory.mkdir()

    assert load_macos_installer(link) is None
    assert load_macos_installer(directory) is None


@pytest.mark.parametrize(
    "content",
    [
        b"not an installer at all",
        b"xar!",
        b"zip!" + b"\0" * 200,
        _installer_bytes()[:40],
        _installer_bytes()[:-2_500],
    ],
    ids=["text", "header-only", "wrong-magic", "truncated-toc", "truncated-heap"],
)
def test_a_file_that_is_not_a_complete_installer_gives_no_facts(
    tmp_path: Path, content: bytes
) -> None:
    assert load_macos_installer(_write(tmp_path, content)) is None


@pytest.mark.parametrize(
    "distribution",
    [
        _distribution(bundle_id="org.example.other"),
        _distribution("2026.12.13"),
        _distribution("v2026.12.13.1"),
        _distribution("2026.12.13.0"),
        _distribution("2026.12.13.1234"),
        _distribution("2026.12.13.1; drop"),
        _distribution("<b>"),
        "<installer-gui-script>",
        "<installer-gui-script/>",
        '<!DOCTYPE x [<!ENTITY a "b">]><installer-gui-script/>',
    ],
)
def test_a_version_that_is_not_a_graf_release_gives_no_facts(
    tmp_path: Path, distribution: str
) -> None:
    assert load_macos_installer(_write(tmp_path, _installer_bytes(distribution))) is None


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be", "utf-32"])
def test_an_installer_script_in_a_wide_encoding_is_refused(tmp_path: Path, encoding: str) -> None:
    # A byte-wise DOCTYPE search cannot see markers written in UTF-16 or UTF-32,
    # so such a script must never reach the XML parser, even a harmless one.
    harmless = _distribution().encode(encoding)
    hostile = (
        '<!DOCTYPE x [<!ENTITY a "b">]>' + _distribution("2026.12.13.1").split("?>", 1)[1]
    ).encode(encoding)

    assert load_macos_installer(_write(tmp_path, _installer_bytes(harmless))) is None
    assert load_macos_installer(_write(tmp_path, _installer_bytes(hostile))) is None


def test_two_different_versions_in_one_package_give_no_facts(tmp_path: Path) -> None:
    second = (
        _distribution("2026.12.14.1").split("<bundle-version>")[1].split("</bundle-version>")[0]
    )
    distribution = _distribution("2026.12.13.1").replace(
        "</bundle-version>", second + "</bundle-version>", 1
    )

    assert load_macos_installer(_write(tmp_path, _installer_bytes(distribution))) is None


def test_an_unknown_encoding_gives_no_facts(tmp_path: Path) -> None:
    content = _installer_bytes(_distribution(), style="application/x-bzip2")

    assert load_macos_installer(_write(tmp_path, content)) is None


def test_a_stored_distribution_is_accepted(tmp_path: Path) -> None:
    content = _installer_bytes(_distribution(), style="application/octet-stream")

    assert load_macos_installer(_write(tmp_path, content)).version == "2026.12.13.1"


def test_a_decompression_bomb_is_refused_without_reading_it(tmp_path: Path) -> None:
    bomb = ("<installer-gui-script>" + " " * 5_000_000 + "</installer-gui-script>").encode()
    content = _installer_bytes(bomb)

    assert len(content) < 20_000
    assert load_macos_installer(_write(tmp_path, content)) is None


def test_an_entry_outside_the_file_gives_no_facts(tmp_path: Path) -> None:
    content = _installer_bytes(_distribution(), padding=0)
    assert load_macos_installer(_write(tmp_path, content[:-3])) is None


def test_lookup_failure_is_not_raised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _write(tmp_path, _installer_bytes())

    def unreadable(*_args: object, **_kwargs: object) -> None:
        raise PermissionError

    monkeypatch.setattr(installer_module.os, "open", unreadable)
    installer_module._VERSION_CACHE.clear()

    assert load_macos_installer(path) is None


def test_a_file_replaced_during_the_lookup_keeps_size_and_version_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = _installer_bytes(_distribution("2026.12.13.1"))
    new = _installer_bytes(_distribution("2026.12.14.2"), padding=5_000)
    path = _write(tmp_path, old)
    replacement = _write(tmp_path, new, "replacement.pkg")
    real_open = installer_module.os.open

    def open_then_replace(target: object, *args: object, **kwargs: object) -> int:
        descriptor = real_open(target, *args, **kwargs)
        # The atomic swap that a release does lands right after the open.
        replacement.replace(path)
        return descriptor

    monkeypatch.setattr(installer_module.os, "open", open_then_replace)
    installer_module._VERSION_CACHE.clear()

    release = load_macos_installer(path)

    assert release == MacosInstaller(version="2026.12.13.1", size_bytes=len(old))
    monkeypatch.undo()
    assert load_macos_installer(path) == MacosInstaller(version="2026.12.14.2", size_bytes=len(new))


def test_the_version_cache_stays_small(tmp_path: Path) -> None:
    installer_module._VERSION_CACHE.clear()
    for index in range(6):
        path = _write(
            tmp_path, _installer_bytes(_distribution(f"2026.12.13.{index + 1}")), f"{index}.pkg"
        )
        assert load_macos_installer(path).version == f"2026.12.13.{index + 1}"

    assert len(installer_module._VERSION_CACHE) <= 4


def _download_page(**context: object) -> str:
    return render_template(
        "public/download.html",
        page_title="Скачать ГРАФ для macOS",
        start_url="/login?next=/meetings",
        public_analytics={},
        canonical_url="https://rec.2brain.pro/download",
        social_title="Скачать ГРАФ",
        social_description="Приложение для записи и расшифровки встреч.",
        **context,
    )


def test_download_page_shows_version_and_size_only_when_they_are_proven() -> None:
    html = _download_page(macos_installer=MacosInstaller("2026.12.13.1", 6_258_386))

    assert "data-installer-facts" in html
    assert "<span data-installer-version>2026.12.13.1</span>" in html
    assert "<span data-installer-size>6,3 МБ</span>" in html


def test_download_page_without_proof_names_no_numbers() -> None:
    html = _download_page()

    assert "data-installer-facts" not in html
    assert "data-installer-version" not in html
    assert "data-installer-size" not in html


def test_download_page_tells_the_truth_about_windows_without_soon() -> None:
    html = _download_page()

    assert 'data-platform="windows" data-platform-status="planned"' in html
    assert "Версии для Windows пока нет" in html
    assert "Microsoft Store" in html
    assert "Скоро" not in html
    assert "скоро" not in html
    assert "появится позже" not in html
    assert "Скачать установщик ГРАФ для Windows" not in html
