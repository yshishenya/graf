"""Version and size of the macOS installer for the public download page.

The page shows these two facts only when the server can read them from the very
file it delivers: the size is the size of ``graf.pkg`` on disk and the version is
the version of the GRAF application recorded inside that package (the
``Distribution`` file of the installer archive). Nothing is taken from the
appcast or from a settings value, because those can name a different release
than the file a visitor actually downloads.

The module fails closed. A missing, oversized, non-regular or unreadable file,
an archive that is not an installer, or a version that is not a GRAF release
number gives ``None`` and the page shows no numbers at all.
"""

from __future__ import annotations

import os
import re
import stat
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from twobrain_rec_server.admin.presentation import format_bytes
from twobrain_rec_server.public.templates import public_static_dir

INSTALLER_NAME = "graf.pkg"
APP_BUNDLE_ID = "pro.2brain.graf"
DISTRIBUTION_NAME = "Distribution"

XAR_MAGIC = b"xar!"
XAR_HEADER = struct.Struct(">4sHHQQI")
MAX_TOC_COMPRESSED_BYTES = 1_000_000
MAX_TOC_BYTES = 4_000_000
MAX_DISTRIBUTION_COMPRESSED_BYTES = 262_144
MAX_DISTRIBUTION_BYTES = 1_000_000
RELEASE_VERSION = re.compile(r"\d{4}\.\d{2}\.\d{2}\.[1-9]\d{0,2}")
FORBIDDEN_XML_MARKERS = (b"<!DOCTYPE", b"<!ENTITY")


@dataclass(frozen=True)
class MacosInstaller:
    """The installer exactly as the public page may describe it."""

    version: str
    size_bytes: int

    @property
    def size_label(self) -> str:
        """Decimal units (base 1000), as everywhere else in the product."""
        return format_bytes(self.size_bytes)


def macos_installer_path() -> Path:
    return Path(public_static_dir(), "downloads", INSTALLER_NAME)


def load_macos_installer(path: Path | None = None) -> MacosInstaller | None:
    """Return the installer facts, or ``None`` when they cannot be proven."""
    path = macos_installer_path() if path is None else path
    try:
        # O_NOFOLLOW refuses a symlink without following it; O_NONBLOCK keeps a
        # FIFO from hanging the page. Size, identity and content all come from
        # this one open file, so a file replaced while the page renders cannot
        # mix the size of the old file with the version of the new one.
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        with os.fdopen(descriptor, "rb") as installer:
            info = os.fstat(installer.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
                return None
            identity = (
                str(path),
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )
            version = _installer_version(installer, identity)
    except OSError:
        return None
    if version is None:
        return None
    return MacosInstaller(version=version, size_bytes=info.st_size)


_VERSION_CACHE: dict[tuple[object, ...], str | None] = {}
_VERSION_CACHE_LIMIT = 4


def _installer_version(installer, identity: tuple[object, ...]) -> str | None:
    """Read the version once per distinct file; ``identity`` is the cache key."""
    if identity in _VERSION_CACHE:
        return _VERSION_CACHE[identity]
    try:
        version = _read_version(installer, int(identity[3]))
    except (OSError, ValueError, zlib.error, ElementTree.ParseError):
        version = None
    if len(_VERSION_CACHE) >= _VERSION_CACHE_LIMIT:
        _VERSION_CACHE.pop(next(iter(_VERSION_CACHE)))
    _VERSION_CACHE[identity] = version
    return version


def _read_version(installer, file_size: int) -> str | None:
    header = installer.read(XAR_HEADER.size)
    if len(header) != XAR_HEADER.size:
        return None
    magic, header_size, _version, toc_compressed, toc_size, _checksum = XAR_HEADER.unpack(header)
    if magic != XAR_MAGIC or header_size < XAR_HEADER.size:
        return None
    if not 0 < toc_compressed <= MAX_TOC_COMPRESSED_BYTES or not 0 < toc_size <= MAX_TOC_BYTES:
        return None
    heap_start = header_size + toc_compressed
    if heap_start >= file_size:
        return None
    installer.seek(header_size)
    toc = _inflate(installer.read(toc_compressed), MAX_TOC_BYTES)
    if toc is None:
        return None

    distribution = _distribution_entry(toc)
    if distribution is None:
        return None
    offset, length, size, encoding = distribution
    if (
        not 0 < length <= MAX_DISTRIBUTION_COMPRESSED_BYTES
        or not 0 < size <= MAX_DISTRIBUTION_BYTES
    ):
        return None
    if heap_start + offset + length > file_size:
        return None
    installer.seek(heap_start + offset)
    raw = installer.read(length)
    if encoding == "application/x-gzip":
        content = _inflate(raw, MAX_DISTRIBUTION_BYTES)
    elif encoding == "application/octet-stream":
        content = raw
    else:
        return None
    if content is None:
        return None
    return _bundle_version(content)


def _inflate(data: bytes, limit: int) -> bytes | None:
    """Decompress one zlib stream without trusting the declared sizes."""
    inflater = zlib.decompressobj()
    content = inflater.decompress(data, limit + 1)
    if len(content) > limit or inflater.unconsumed_tail or not inflater.eof:
        return None
    return content


def _parse_xml(content: bytes) -> ElementTree.Element | None:
    # The marker search below is byte-wise, so it would not see a DOCTYPE written
    # in UTF-16 or UTF-32, which the XML parser still reads. Real installer
    # scripts are UTF-8 or ASCII: a NUL byte or a wide-character mark means the
    # file is not one, and nothing is taken from it.
    if b"\x00" in content or content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return None
    upper = content.upper()
    if any(marker in upper for marker in FORBIDDEN_XML_MARKERS):
        return None
    return ElementTree.fromstring(content)


def _distribution_entry(toc: bytes) -> tuple[int, int, int, str] | None:
    root = _parse_xml(toc)
    table = root.find("toc") if root is not None else None
    if table is None:
        return None
    for entry in table.findall("file"):
        if entry.findtext("name") != DISTRIBUTION_NAME:
            continue
        data = entry.find("data")
        if data is None:
            return None
        encoding = data.find("encoding")
        offset, length, size = (data.findtext(key, "") for key in ("offset", "length", "size"))
        if encoding is None or not all(
            value.isascii() and value.isdigit() for value in (offset, length, size)
        ):
            return None
        return int(offset), int(length), int(size), encoding.get("style", "")
    return None


def _bundle_version(distribution: bytes) -> str | None:
    root = _parse_xml(distribution)
    if root is None:
        return None
    versions = {
        bundle.get("CFBundleShortVersionString", "")
        for bundle in root.iter("bundle")
        if bundle.get("id") == APP_BUNDLE_ID
    }
    if len(versions) != 1:
        return None
    version = versions.pop()
    return version if RELEASE_VERSION.fullmatch(version) else None
