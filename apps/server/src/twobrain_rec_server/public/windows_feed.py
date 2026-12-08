"""Public Windows release feed for the download page (F200/T140).

The signed package never enters the image. On the production host
``infra/runtime/public-downloads`` is mounted read-only over the static
``downloads`` directory, and the release operator writes the package, its
framework dependencies, the ``.appinstaller`` and ``release.json`` there.

This module is the only place that decides whether the public page may offer a
Windows download. It fails closed: a missing, malformed or development-signed
manifest leaves the card in its planned state, so the page never promises a file
the server does not serve.
"""

from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from twobrain_rec_server.public.templates import PUBLIC_STATIC_URL, public_static_dir

RELEASE_MANIFEST = "release.json"
WINDOWS_FEED_DIRECTORY = "windows"
MAX_MANIFEST_BYTES = 16_384
DEVELOPMENT_PUBLISHER = "CN=GRAF"
MANIFEST_KEYS = frozenset({"version", "appinstaller", "package", "package_sha256", "publisher"})
SAFE_FILE_NAME = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")


@dataclass(frozen=True)
class WindowsRelease:
    """One published Windows release as the public page may show it."""

    version: str
    appinstaller: str
    package: str
    package_sha256: str
    publisher: str

    @property
    def appinstaller_url(self) -> str:
        return f"{PUBLIC_STATIC_URL}/downloads/{WINDOWS_FEED_DIRECTORY}/{self.appinstaller}"


def windows_feed_directory() -> Path:
    return Path(public_static_dir(), "downloads", WINDOWS_FEED_DIRECTORY)


def _valid_quad(version: object) -> bool:
    if not isinstance(version, str):
        return False
    parts = version.split(".")
    # isdigit() also accepts non-ASCII digits such as superscripts, which int()
    # then rejects; require plain ASCII decimal before any conversion.
    if len(parts) != 4 or not all(
        part.isascii() and part.isdigit() and len(part) <= 5 for part in parts
    ):
        return False
    return all(int(part) <= 65535 for part in parts)


def _valid_file_name(name: object, suffix: str) -> bool:
    if not isinstance(name, str) or not name.endswith(suffix):
        return False
    if not 0 < len(name) <= 128:
        return False
    return set(name) <= SAFE_FILE_NAME and name[0].isalnum()


def _read_manifest(directory: Path) -> dict[str, object] | None:
    manifest = directory / RELEASE_MANIFEST
    try:
        # lstat inspects the path itself: a symlink is rejected without being
        # followed, and a file replaced mid-read fails closed below.
        info = os.lstat(manifest)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_MANIFEST_BYTES:
            return None
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or set(payload) != MANIFEST_KEYS:
        return None
    return payload


def load_windows_release(directory: Path | None = None) -> WindowsRelease | None:
    """Return the published release, or ``None`` when the card must stay planned."""

    directory = windows_feed_directory() if directory is None else directory
    payload = _read_manifest(directory)
    if payload is None:
        return None
    version = payload["version"]
    appinstaller = payload["appinstaller"]
    package = payload["package"]
    digest = payload["package_sha256"]
    publisher = payload["publisher"]
    if not _valid_quad(version) or not isinstance(publisher, str):
        return None
    if not publisher.strip() or publisher.strip().upper() == DEVELOPMENT_PUBLISHER:
        return None
    if not _valid_file_name(appinstaller, ".appinstaller") or not _valid_file_name(package, ".msix"):
        return None
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        return None
    try:
        for name in (appinstaller, package):
            info = os.lstat(directory / name)
            if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
                return None
    except OSError:
        # A file removed or replaced while the page renders must not fail the
        # request: the card simply stays planned.
        return None
    return WindowsRelease(
        version=version,
        appinstaller=appinstaller,
        package=package,
        package_sha256=digest,
        publisher=publisher.strip(),
    )
