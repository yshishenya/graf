#!/usr/bin/env bash
# Publish one already signed Sparkle archive, optional macOS installer (.pkg)
# and appcast atomically.
#
# The versioned archive is installed first, optional graf.pkg second, and the
# signed appcast is replaced last; the previous graf.pkg and appcast are
# retained as rollback copies. Any failure restores previous files and removes
# an archive this attempt installed.
set -euo pipefail

VERSION=""
ARCHIVE=""
APPCAST=""
PKG=""
DELTAS=()
REMOTE_HOST="${TWOBRAIN_DEPLOY_HOST:-${GRAF_UPDATE_DEPLOY_HOST:-2brain.dev}}"
REMOTE_ROOT="${TWOBRAIN_DEPLOY_PATH:-/opt/projects/2brain-rec}"
REMOTE_PUBLIC_DIR="${REMOTE_ROOT%/}/infra/runtime/public-downloads"
REMOTE_PATH="${GRAF_UPDATE_DEPLOY_PATH:-$REMOTE_PUBLIC_DIR}"
FEED_URL="${GRAF_UPDATE_FEED_URL:-https://rec.2brain.pro/static/public/downloads/graf-appcast.xml}"
SOURCE_SHA=""
DRY_RUN=0

usage() {
  cat >&2 <<'EOF'
usage: infra/scripts/publish-appcast-remote.sh --version YYYY.MM.DD.N \
  --archive GRAF-YYYY.MM.DD.N.zip --appcast graf-appcast.xml [--delta GRAFYYYY.MM.DD.N-PREV.delta ...] [--pkg GRAF-YYYY.MM.DD.N.pkg] [options]

Publishes versioned Sparkle assets (and optionally signed binary deltas and the
signed graf.pkg installer) to the public download host. The archive is installed
first, deltas second, graf.pkg third, and graf-appcast.xml last; previous
graf.pkg and appcast copies are retained and every failed transaction is rolled
back.

  --delta PATH            Optional signed Sparkle binary delta (repeatable)
  --pkg PATH              Optional signed GRAF-YYYY.MM.DD.N.pkg to publish as graf.pkg
  --host HOST             SSH host (default: TWOBRAIN_DEPLOY_HOST/2brain.dev)
  --remote-path PATH      Public directory on the host (default: TWOBRAIN_DEPLOY_PATH/infra/runtime/public-downloads)
  --feed-url URL          Expected public Sparkle feed URL
  --source-sha SHA        Required exact source SHA bound to the signed assets
  --dry-run               Validate local inputs and print the plan only
EOF
}

fail() {
  printf 'appcast_publish=blocked reason=%s\n' "$*" >&2
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version) VERSION="${2:-}"; shift 2 ;;
    --archive) ARCHIVE="${2:-}"; shift 2 ;;
    --appcast) APPCAST="${2:-}"; shift 2 ;;
    --delta) DELTAS+=("${2:-}"); shift 2 ;;
    --pkg) PKG="${2:-}"; shift 2 ;;
    --host) REMOTE_HOST="${2:-}"; shift 2 ;;
    --remote-path) REMOTE_PATH="${2:-}"; shift 2 ;;
    --feed-url) FEED_URL="${2:-}"; shift 2 ;;
    --source-sha) SOURCE_SHA="${2:-}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage; exit 64 ;;
  esac
done

[[ "$VERSION" =~ ^[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[1-9][0-9]*$ ]] || fail "invalid_version"
[[ -n "$ARCHIVE" && -f "$ARCHIVE" && ! -L "$ARCHIVE" ]] || fail "archive_missing"
[[ -n "$APPCAST" && -f "$APPCAST" && ! -L "$APPCAST" ]] || fail "appcast_missing"
[[ "$(basename "$ARCHIVE")" == "GRAF-${VERSION}.zip" ]] || fail "archive_name_mismatch"
[[ "$(basename "$APPCAST")" == "graf-appcast.xml" ]] || fail "appcast_name_mismatch"
[[ -n "$SOURCE_SHA" ]] || fail "source_sha_required"
if [[ ! "$SOURCE_SHA" =~ ^[0-9a-f]{40}$ ]]; then
  fail "invalid_source_sha"
fi
[[ "$REMOTE_PUBLIC_DIR" == /* ]] || fail "remote_path_not_absolute"
case "$REMOTE_PUBLIC_DIR" in
  *[!A-Za-z0-9_./-]*|*..*|*/./*|*/../*) fail "remote_path_not_canonical" ;;
esac
[[ "$REMOTE_PATH" == "$REMOTE_PUBLIC_DIR" ]] || fail "remote_path_not_allowed"
[[ "$REMOTE_HOST" =~ ^[A-Za-z0-9][A-Za-z0-9_.@:-]*$ ]] || fail "remote_host_invalid"

archive_size() {
  LC_ALL=C wc -c <"$1" | tr -d '[:space:]'
}

archive_bytes="$(archive_size "$ARCHIVE")"
[[ "$archive_bytes" -gt 0 ]] || fail "archive_empty"

pkg_bytes=""
pkg_sha=""
pkg_name=""
if [[ -n "$PKG" ]]; then
  [[ -f "$PKG" && ! -L "$PKG" ]] || fail "pkg_missing"
  [[ "$(basename "$PKG")" == "GRAF-${VERSION}.pkg" ]] || fail "pkg_name_mismatch"
  pkg_bytes="$(archive_size "$PKG")"
  [[ "$pkg_bytes" -gt 0 ]] || fail "pkg_empty"
  pkg_version="$(python3 - "$PKG" "$VERSION" <<'PY'
from __future__ import annotations

import os
import re
import stat
import struct
import sys
import zlib
from xml.etree import ElementTree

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


def inflate(data: bytes, limit: int) -> bytes:
    inflater = zlib.decompressobj()
    content = inflater.decompress(data, limit + 1)
    if len(content) > limit or inflater.unconsumed_tail or not inflater.eof:
        raise ValueError("invalid zlib stream in pkg")
    return content


def parse_xml(content: bytes) -> ElementTree.Element:
    if b"\x00" in content or content.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError("unsupported XML encoding in pkg")
    upper = content.upper()
    if any(marker in upper for marker in FORBIDDEN_XML_MARKERS):
        raise ValueError("forbidden XML marker in pkg")
    return ElementTree.fromstring(content)


def read_pkg_version(path: str) -> str:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as installer:
        info = os.fstat(installer.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
            raise ValueError("pkg is not a regular non-empty file")
        header = installer.read(XAR_HEADER.size)
        if len(header) != XAR_HEADER.size:
            raise ValueError("pkg header truncated")
        magic, header_size, _ver, toc_compressed, toc_size, _csum = XAR_HEADER.unpack(header)
        if magic != XAR_MAGIC or header_size < XAR_HEADER.size:
            raise ValueError("pkg is not a valid xar archive")
        if not 0 < toc_compressed <= MAX_TOC_COMPRESSED_BYTES or not 0 < toc_size <= MAX_TOC_BYTES:
            raise ValueError("pkg toc exceeds bounds")
        heap_start = header_size + toc_compressed
        if heap_start >= info.st_size:
            raise ValueError("pkg toc out of file bounds")
        installer.seek(header_size)
        toc = inflate(installer.read(toc_compressed), MAX_TOC_BYTES)
        table = parse_xml(toc).find("toc")
        if table is None:
            raise ValueError("pkg toc missing")
        distribution = None
        for entry in table.findall("file"):
            if entry.findtext("name") != DISTRIBUTION_NAME:
                continue
            data = entry.find("data")
            if data is None:
                raise ValueError("pkg Distribution data missing")
            encoding = data.find("encoding")
            offset, length, size = (data.findtext(key, "") for key in ("offset", "length", "size"))
            if encoding is None or not all(v.isascii() and v.isdigit() for v in (offset, length, size)):
                raise ValueError("pkg Distribution metadata invalid")
            distribution = (int(offset), int(length), int(size), encoding.get("style", ""))
            break
        if distribution is None:
            raise ValueError("pkg Distribution entry missing")
        offset, length, size, encoding = distribution
        if not 0 < length <= MAX_DISTRIBUTION_COMPRESSED_BYTES or not 0 < size <= MAX_DISTRIBUTION_BYTES:
            raise ValueError("pkg Distribution exceeds bounds")
        if heap_start + offset + length > info.st_size:
            raise ValueError("pkg Distribution out of file bounds")
        installer.seek(heap_start + offset)
        raw = installer.read(length)
        if encoding == "application/x-gzip":
            content = inflate(raw, MAX_DISTRIBUTION_BYTES)
        elif encoding == "application/octet-stream":
            content = raw
        else:
            raise ValueError("unsupported pkg Distribution encoding")
        root = parse_xml(content)
        versions = {
            bundle.get("CFBundleShortVersionString", "")
            for bundle in root.iter("bundle")
            if bundle.get("id") == APP_BUNDLE_ID
        }
        if len(versions) != 1:
            raise ValueError("pkg Distribution must declare one GRAF bundle version")
        found = versions.pop()
        if not RELEASE_VERSION.fullmatch(found):
            raise ValueError("pkg Distribution version is not a valid GRAF release version")
        return found


pkg_path, expected_version = sys.argv[1:]
try:
    actual_version = read_pkg_version(pkg_path)
except (OSError, ValueError, zlib.error, ElementTree.ParseError) as exc:
    raise SystemExit(f"pkg_invalid: {exc}") from None
if actual_version != expected_version:
    raise SystemExit(f"pkg_version_mismatch: pkg has {actual_version}, expected {expected_version}")
print(actual_version)
PY
  )" || fail "pkg_version_validation_failed"
  pkg_sha="$(shasum -a 256 "$PKG" | awk '{print $1}')"
  pkg_name="GRAF-${VERSION}.pkg"
  printf 'pkg_local_validation=pass version=%s pkg_bytes=%s pkg_sha256=%s\n' \
    "$pkg_version" "$pkg_bytes" "$pkg_sha"
fi

# Validate the signed feed and its immutable prepared inputs before any network
# mutation. The macOS signer already ran the full Developer ID, Sparkle and
# trust validators before this handoff; these files bind that result to this
# exact archive, appcast, release and source commit.
ARTIFACT_DIR="$(dirname "$ARCHIVE")"
CHECKSUM_FILE="$ARTIFACT_DIR/GRAF-${VERSION}.sha256"
ATTESTATION_FILE="$ARTIFACT_DIR/GRAF-${VERSION}-signing-attestation.json"
[[ -f "$CHECKSUM_FILE" && ! -L "$CHECKSUM_FILE" ]] || fail "checksum_missing"
[[ -f "$ATTESTATION_FILE" && ! -L "$ATTESTATION_FILE" ]] || fail "signing_attestation_missing"

delta_names_csv=""
delta_count=0
delta_manifest_lines=""
if [[ ${#DELTAS[@]} -gt 0 ]]; then
  for delta_path in "${DELTAS[@]}"; do
    [[ -n "$delta_path" && -f "$delta_path" && ! -L "$delta_path" ]] || fail "delta_missing"
    delta_base="$(basename "$delta_path")"
    [[ "$delta_base" =~ ^GRAF-?${VERSION//./\\.}-[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[1-9][0-9]*\.delta$ ]] ||
      fail "delta_name_mismatch"
    delta_size="$(archive_size "$delta_path")"
    [[ "$delta_size" -gt 0 ]] || fail "delta_empty"
    if [[ ",$delta_names_csv," == *",$delta_base,"* ]]; then
      fail "delta_duplicate"
    fi
    delta_sha="$(shasum -a 256 "$delta_path" | awk '{print $1}')"
    if [[ -n "$delta_names_csv" ]]; then
      delta_names_csv="${delta_names_csv},${delta_base}"
    else
      delta_names_csv="$delta_base"
    fi
    delta_manifest_lines+="${delta_base}"$'\t'"${delta_size}"$'\t'"${delta_sha}"$'\n'
    delta_count=$((delta_count + 1))
  done
fi

local_appcast_signature="$(DELTA_MANIFEST="$delta_manifest_lines" python3 - "$APPCAST" "$VERSION" "$archive_bytes" "$FEED_URL" <<'PY'
from __future__ import annotations

import datetime
import os
import re
import sys
from urllib.parse import urlparse
from xml.etree import ElementTree

path, version, archive_bytes, feed_url = sys.argv[1:]
raw = open(path, "rb").read()
if b"\x00" in raw or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
    raise SystemExit("appcast contains forbidden XML construct")
root = ElementTree.fromstring(raw)

def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]

def calver_tuple(value: str) -> tuple[int, int, int, int]:
    if not re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[1-9][0-9]*", value):
        raise SystemExit(f"invalid delta version: {value}")
    y, m, d, n = map(int, value.split("."))
    datetime.date(y, m, d)
    return (y, m, d, n)

items = [node for node in root.iter() if local(node.tag) == "item"]
matching = []
for item in items:
    values = {local(child.tag): (child.text or "").strip() for child in item}
    if values.get("version") == version:
        matching.append((item, values))
if len(matching) != 1:
    raise SystemExit(f"appcast must contain one item for {version}, found {len(matching)}")
item, values = matching[0]
enclosure = next((child for child in item if local(child.tag) == "enclosure"), None)
if enclosure is None:
    raise SystemExit("appcast item has no enclosure")
signature = next((value for key, value in enclosure.attrib.items() if local(key) == "edSignature"), "")
if not signature:
    raise SystemExit("appcast item has no Sparkle signature")
url = enclosure.attrib.get("url", "")
parsed = urlparse(url)
feed = urlparse(feed_url)
feed_dir = feed.path.rsplit("/", 1)[0]
expected_name = f"GRAF-{version}.zip"
expected_path = feed_dir + f"/{expected_name}"
if parsed.scheme != "https" or parsed.netloc != feed.netloc or parsed.path != expected_path:
    raise SystemExit("appcast enclosure is not the expected HTTPS public archive")
if enclosure.attrib.get("length") != archive_bytes:
    raise SystemExit("appcast enclosure length differs from the archive")

supplied = {}
for line in os.environ.get("DELTA_MANIFEST", "").splitlines():
    if not line.strip():
        continue
    name, size, _sha = line.split("\t")
    supplied[name] = size

deltas_nodes = [child for child in item if local(child.tag) == "deltas"]
if len(deltas_nodes) > 1:
    raise SystemExit("appcast item has multiple sparkle:deltas elements")
declared = {}
current_tuple = calver_tuple(version)
name_re = re.compile(rf"GRAF-?{re.escape(version)}-([0-9]{{4}}\.[0-9]{{2}}\.[0-9]{{2}}\.[1-9][0-9]*)\.delta")
if deltas_nodes:
    seen_from = set()
    for denc in [child for child in deltas_nodes[0] if local(child.tag) == "enclosure"]:
        durl = denc.attrib.get("url", "")
        if any(ch in durl for ch in "@?#;") or any(ch.isspace() for ch in durl):
            raise SystemExit("appcast delta URL must be canonical and credential-free")
        dparsed = urlparse(durl)
        if (
            dparsed.scheme != "https"
            or dparsed.netloc != feed.netloc
            or dparsed.params
            or not dparsed.path.startswith(feed_dir + "/")
        ):
            raise SystemExit(f"appcast delta URL is outside feed directory: {durl}")
        dname = dparsed.path[len(feed_dir) + 1:]
        match = name_re.fullmatch(dname)
        if not match or "/" in dname or durl != f"https://{feed.netloc}{feed_dir}/{dname}":
            raise SystemExit(f"appcast delta filename invalid: {dname}")
        delta_from = next((v for k, v in denc.attrib.items() if local(k) == "deltaFrom"), "")
        if not delta_from or delta_from != match.group(1) or calver_tuple(delta_from) >= current_tuple:
            raise SystemExit(f"appcast deltaFrom invalid for {dname}")
        if dname in declared or delta_from in seen_from:
            raise SystemExit(f"duplicate appcast delta entry: {dname}")
        seen_from.add(delta_from)
        dsig = next((v for k, v in denc.attrib.items() if local(k) == "edSignature"), "")
        dlen = denc.attrib.get("length", "")
        if not dsig or not dlen.isascii() or not dlen.isdigit() or int(dlen) <= 0:
            raise SystemExit(f"appcast delta metadata invalid for {dname}")
        declared[dname] = dlen

if set(declared) != set(supplied):
    missing = ", ".join(sorted(set(declared) - set(supplied))) or "none"
    extra = ", ".join(sorted(set(supplied) - set(declared))) or "none"
    raise SystemExit(f"appcast delta files mismatch: missing={missing} unexpected={extra}")
for dname, dlen in declared.items():
    if supplied[dname] != dlen:
        raise SystemExit(f"appcast delta length differs from file for {dname}")
print(signature)
PY
)"

DELTA_MANIFEST="$delta_manifest_lines" python3 - "$ARCHIVE" "$APPCAST" "$CHECKSUM_FILE" "$ATTESTATION_FILE" "$VERSION" "$SOURCE_SHA" <<'PY'
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import sys

archive_path, appcast_path, checksum_path, attestation_path = map(pathlib.Path, sys.argv[1:5])
version, source_sha = sys.argv[5:]

expected = {
    archive_path.name: hashlib.sha256(archive_path.read_bytes()).hexdigest(),
    appcast_path.name: hashlib.sha256(appcast_path.read_bytes()).hexdigest(),
}
for line in os.environ.get("DELTA_MANIFEST", "").splitlines():
    if not line.strip():
        continue
    name, _size, digest = line.split("\t")
    expected[name] = digest
observed = {}
for line in checksum_path.read_text(encoding="utf-8").splitlines():
    if not line.strip():
        continue
    fields = line.split()
    if len(fields) != 2:
        raise SystemExit("release checksum file is malformed")
    digest, name = fields
    name = name[1:] if name.startswith("*") else name
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or name not in expected or name in observed:
        raise SystemExit("release checksum file is malformed")
    observed[name] = digest
if observed != expected:
    raise SystemExit("release checksum does not match prepared bytes")

try:
    attestation = json.loads(attestation_path.read_text(encoding="utf-8"))
except (OSError, UnicodeError, json.JSONDecodeError) as error:
    raise SystemExit(f"signing attestation is malformed: {error}") from None
if not isinstance(attestation, dict):
    raise SystemExit("signing attestation is malformed")
if attestation.get("releaseRef") != f"v{version}":
    raise SystemExit("signing attestation releaseRef does not match the requested version")
if attestation.get("commit") != source_sha:
    raise SystemExit("signing attestation commit does not match source SHA")
PY
printf 'appcast_local_validation=pass version=%s archive_bytes=%s deltas=%s signature=present\n' \
  "$VERSION" "$archive_bytes" "$delta_count"

archive_sha="$(shasum -a 256 "$ARCHIVE" | awk '{print $1}')"
appcast_sha="$(shasum -a 256 "$APPCAST" | awk '{print $1}')"
printf 'appcast_artifact_binding=pass version=%s source_sha=%s\n' "$VERSION" "$SOURCE_SHA"

if [[ "$DRY_RUN" == "1" ]]; then
  if [[ -n "$PKG" ]]; then
    printf 'appcast_publish=dry_run version=%s archive_bytes=%s archive_sha256=%s appcast_sha256=%s deltas=%s pkg_bytes=%s pkg_sha256=%s host=%s path=%s\n' \
      "$VERSION" "$archive_bytes" "$archive_sha" "$appcast_sha" "$delta_count" "$pkg_bytes" "$pkg_sha" "$REMOTE_HOST" "$REMOTE_PATH"
  else
    printf 'appcast_publish=dry_run version=%s archive_bytes=%s archive_sha256=%s appcast_sha256=%s deltas=%s host=%s path=%s\n' \
      "$VERSION" "$archive_bytes" "$archive_sha" "$appcast_sha" "$delta_count" "$REMOTE_HOST" "$REMOTE_PATH"
  fi
  exit 0
fi

verify_public_feed() {
  local live_feed feed_info live_archive live_length live_signature archive_info archive_status
  local live_download_bytes live_archive_sha live_archive_file
  live_feed="$(curl -fsSL --connect-timeout 10 --max-time 90 --retry 3 --retry-delay 1 --retry-all-errors "$FEED_URL")" \
    || { printf 'appcast_publish=blocked reason=public_feed_unreachable\n' >&2; return 1; }
  feed_info="$(LIVE_APPCAST="$live_feed" python3 - "$VERSION" "$FEED_URL" <<'PY'
from __future__ import annotations

import os
import sys
from urllib.parse import urlparse
from xml.etree import ElementTree

version, feed_url = sys.argv[1:]
raw_live = os.environ["LIVE_APPCAST"].encode("utf-8")
if b"\x00" in raw_live or b"<!DOCTYPE" in raw_live.upper() or b"<!ENTITY" in raw_live.upper():
    raise SystemExit("public appcast contains forbidden XML construct")
root = ElementTree.fromstring(raw_live)
items = [node for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "item"]
matching = []
for item in items:
    children = {child.tag.rsplit("}", 1)[-1]: child for child in item}
    version_node = children.get("version")
    if version_node is not None and (version_node.text or "").strip() == version:
        matching.append(item)
if len(matching) != 1:
    raise SystemExit(f"public appcast must contain one item for {version}, found {len(matching)}")
item = matching[0]
enclosure = next((child for child in item if child.tag.rsplit("}", 1)[-1] == "enclosure"), None)
if enclosure is None:
    raise SystemExit("public appcast item has no enclosure")
signature = next((value for key, value in enclosure.attrib.items() if key.rsplit("}", 1)[-1] == "edSignature"), "")
if not signature:
    raise SystemExit("public appcast item has no Sparkle signature")
url = enclosure.attrib.get("url", "")
length = enclosure.attrib.get("length", "")
parsed = urlparse(url)
feed = urlparse(feed_url)
expected_path = feed.path.rsplit("/", 1)[0] + f"/GRAF-{version}.zip"
if parsed.scheme != "https" or parsed.netloc != feed.netloc or parsed.path != expected_path:
    raise SystemExit("public appcast enclosure is not the expected HTTPS archive")
if not length.isdigit():
    raise SystemExit("public appcast enclosure length is not numeric")
print(url, length, signature)
PY
  )" || { printf 'appcast_publish=blocked reason=public_feed_invalid\n' >&2; return 1; }
  read -r live_archive live_length live_signature <<<"$feed_info"
  [[ -n "$live_archive" && -n "$live_length" && -n "$live_signature" ]] \
    || { printf 'appcast_publish=blocked reason=public_feed_fields_missing\n' >&2; return 1; }
  [[ "$live_signature" == "$local_appcast_signature" ]] \
    || { printf 'appcast_publish=blocked reason=public_appcast_signature_mismatch\n' >&2; return 1; }
  [[ "$live_length" == "$archive_bytes" ]] \
    || { printf 'appcast_publish=blocked reason=public_archive_length_mismatch enclosure=%s local=%s\n' \
      "$live_length" "$archive_bytes" >&2; return 1; }
  live_archive_file="$(mktemp "${TMPDIR:-/tmp}/graf-live-archive.XXXXXX")" \
    || { printf 'appcast_publish=blocked reason=public_archive_tempfile_failed\n' >&2; return 1; }
  archive_info="$(curl -fsSL --connect-timeout 10 --max-time 180 --retry 3 --retry-delay 1 --retry-all-errors \
    -o "$live_archive_file" -w '%{http_code} %{size_download}' "$live_archive")" \
    || { rm -f "$live_archive_file"; printf 'appcast_publish=blocked reason=public_archive_unreachable\n' >&2; return 1; }
  read -r archive_status live_download_bytes <<<"$archive_info"
  live_archive_sha="$(shasum -a 256 "$live_archive_file" | awk '{print $1}')"
  rm -f "$live_archive_file"
  [[ "$archive_status" == "200" && "$live_download_bytes" == "$live_length" \
     && "$live_download_bytes" == "$archive_bytes" ]] \
    || { printf 'appcast_publish=blocked reason=public_archive_length_mismatch status=%s bytes=%s expected=%s\n' \
      "$archive_status" "$live_download_bytes" "$archive_bytes" >&2; return 1; }
  [[ "$live_archive_sha" == "$archive_sha" ]] \
    || { printf 'appcast_publish=blocked reason=public_archive_sha256_mismatch expected=%s observed=%s\n' \
      "$archive_sha" "$live_archive_sha" >&2; return 1; }
  printf 'public_feed=pass version=%s archive_http=%s archive_bytes=%s archive_sha256=%s signature=match\n' \
    "$VERSION" "$archive_status" "$live_download_bytes" "$live_archive_sha"

  local live_deltas_info live_delta_name live_delta_url live_delta_len live_delta_file delta_info delta_http delta_bytes delta_sha expected_delta_len expected_delta_sha
  local live_feed_file
  live_feed_file="$(mktemp "${TMPDIR:-/tmp}/graf-live-feed.XXXXXX")" \
    || { printf 'appcast_publish=blocked reason=public_feed_tempfile_failed\n' >&2; return 1; }
  printf '%s' "$live_feed" >"$live_feed_file"
  live_deltas_info="$(python3 - "$VERSION" "$FEED_URL" "$APPCAST" "$live_feed_file" <<'PY'
from __future__ import annotations

import pathlib
import sys
from urllib.parse import urlparse
from xml.etree import ElementTree

version, feed_url, local_path, live_path = sys.argv[1:5]
feed = urlparse(feed_url)
feed_dir = feed.path.rsplit("/", 1)[0]

def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]

def extract_deltas(xml_bytes: bytes) -> dict[str, tuple[str, str, str, str]]:
    if b"\x00" in xml_bytes or b"<!DOCTYPE" in xml_bytes.upper() or b"<!ENTITY" in xml_bytes.upper():
        raise SystemExit("forbidden XML construct in appcast")
    root = ElementTree.fromstring(xml_bytes)
    items = []
    for node in root.iter():
        if local(node.tag) != "item":
            continue
        ver = next(((c.text or "").strip() for c in node if local(c.tag) == "version"), "")
        if ver == version:
            items.append(node)
    if len(items) != 1:
        raise SystemExit(f"expected one item for {version}")
    deltas_nodes = [c for c in items[0] if local(c.tag) == "deltas"]
    if len(deltas_nodes) > 1:
        raise SystemExit("multiple sparkle:deltas blocks")
    out: dict[str, tuple[str, str, str, str]] = {}
    seen_from: set[str] = set()
    if not deltas_nodes:
        return out
    for enc in [c for c in deltas_nodes[0] if local(c.tag) == "enclosure"]:
        url = enc.attrib.get("url", "")
        if any(ch in url for ch in "@?#;") or any(ch.isspace() for ch in url):
            raise SystemExit(f"public delta URL invalid: {url}")
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.netloc != feed.netloc or parsed.params or not parsed.path.startswith(feed_dir + "/"):
            raise SystemExit(f"public delta URL invalid: {url}")
        name = parsed.path[len(feed_dir) + 1:]
        if "/" in name or url != f"https://{feed.netloc}{feed_dir}/{name}":
            raise SystemExit(f"public delta URL not canonical: {url}")
        length = enc.attrib.get("length", "")
        sig = next((v for k, v in enc.attrib.items() if local(k) == "edSignature"), "")
        dfrom = next((v for k, v in enc.attrib.items() if local(k) == "deltaFrom"), "")
        if name in out or dfrom in seen_from:
            raise SystemExit(f"duplicate public delta entry: {name}")
        seen_from.add(dfrom)
        out[name] = (url, length, sig, dfrom)
    return out

local_map = extract_deltas(pathlib.Path(local_path).read_bytes())
live_map = extract_deltas(pathlib.Path(live_path).read_bytes())
if live_map != local_map:
    raise SystemExit("public_deltas_mismatch")
for name in sorted(live_map):
    url, length, _sig, _dfrom = live_map[name]
    print(f"{name}\t{url}\t{length}")
PY
  )" || { rm -f "$live_feed_file"; printf 'appcast_publish=blocked reason=public_deltas_invalid\n' >&2; return 1; }
  rm -f "$live_feed_file"
  if [[ -n "$live_deltas_info" ]]; then
    while IFS=$'\t' read -r live_delta_name live_delta_url live_delta_len; do
      [[ -n "$live_delta_name" ]] || continue
      expected_delta_len="$(printf '%s' "$delta_manifest_lines" | awk -F '\t' -v n="$live_delta_name" '$1 == n { print $2 }')"
      expected_delta_sha="$(printf '%s' "$delta_manifest_lines" | awk -F '\t' -v n="$live_delta_name" '$1 == n { print $3 }')"
      [[ -n "$expected_delta_len" && "$live_delta_len" == "$expected_delta_len" ]] \
        || { printf 'appcast_publish=blocked reason=public_delta_length_mismatch delta=%s\n' "$live_delta_name" >&2; return 1; }
      live_delta_file="$(mktemp "${TMPDIR:-/tmp}/graf-live-delta.XXXXXX")" \
        || { printf 'appcast_publish=blocked reason=public_delta_tempfile_failed\n' >&2; return 1; }
      delta_info="$(curl -fsSL --connect-timeout 10 --max-time 180 --retry 3 --retry-delay 1 --retry-all-errors \
        -o "$live_delta_file" -w '%{http_code} %{size_download}' "$live_delta_url")" \
        || { rm -f "$live_delta_file"; printf 'appcast_publish=blocked reason=public_delta_unreachable delta=%s\n' "$live_delta_name" >&2; return 1; }
      read -r delta_http delta_bytes <<<"$delta_info"
      delta_sha="$(shasum -a 256 "$live_delta_file" | awk '{print $1}')"
      rm -f "$live_delta_file"
      [[ "$delta_http" == "200" && "$delta_bytes" == "$expected_delta_len" ]] \
        || { printf 'appcast_publish=blocked reason=public_delta_length_mismatch delta=%s status=%s bytes=%s expected=%s\n' \
          "$live_delta_name" "$delta_http" "$delta_bytes" "$expected_delta_len" >&2; return 1; }
      [[ "$delta_sha" == "$expected_delta_sha" ]] \
        || { printf 'appcast_publish=blocked reason=public_delta_sha256_mismatch delta=%s\n' "$live_delta_name" >&2; return 1; }
    done <<<"$live_deltas_info"
  fi
  printf 'public_deltas=pass version=%s count=%s\n' "$VERSION" "$delta_count"

  if [[ -n "$PKG" ]]; then
    local base_url live_download_page live_pkg_path live_pkg_file pkg_info pkg_http live_pkg_bytes live_pkg_sha
    base_url="$(python3 -c 'from urllib.parse import urlparse; import sys; u = urlparse(sys.argv[1]); print(f"{u.scheme}://{u.netloc}")' "$FEED_URL")" \
      || { printf 'appcast_publish=blocked reason=public_base_url_invalid\n' >&2; return 1; }
    live_download_page="$(curl -fsSL --connect-timeout 10 --max-time 90 --retry 3 --retry-delay 1 --retry-all-errors "$base_url/download")" \
      || { printf 'appcast_publish=blocked reason=public_download_page_unreachable\n' >&2; return 1; }
    live_pkg_path="$(LIVE_DOWNLOAD_PAGE="$live_download_page" python3 - "$VERSION" <<'PY'
from __future__ import annotations

import os
import re
import sys

expected_version = sys.argv[1]
page = os.environ["LIVE_DOWNLOAD_PAGE"]
version_match = re.search(
    r"<span[^>]*\bdata-installer-version\b[^>]*>\s*([^<\s]+)\s*</span>",
    page,
)
if version_match is None:
    raise SystemExit("public_download_version_missing")
observed_version = version_match.group(1)
if observed_version != expected_version:
    raise SystemExit(
        f"public_download_version_mismatch expected={expected_version} observed={observed_version}"
    )
link_match = re.search(r"(/static/public/downloads/graf[.]pkg[?]v=[0-9a-f]{12})", page)
if link_match is None:
    raise SystemExit("public_download_link_missing")
print(link_match.group(1))
PY
    )" || { printf 'appcast_publish=blocked reason=public_download_page_invalid\n' >&2; return 1; }
    live_pkg_file="$(mktemp "${TMPDIR:-/tmp}/graf-live-pkg.XXXXXX")" \
      || { printf 'appcast_publish=blocked reason=public_pkg_tempfile_failed\n' >&2; return 1; }
    pkg_info="$(curl -fsSL --connect-timeout 10 --max-time 180 --retry 3 --retry-delay 1 --retry-all-errors \
      -o "$live_pkg_file" -w '%{http_code} %{size_download}' "$base_url$live_pkg_path")" \
      || { rm -f "$live_pkg_file"; printf 'appcast_publish=blocked reason=public_pkg_unreachable\n' >&2; return 1; }
    read -r pkg_http live_pkg_bytes <<<"$pkg_info"
    live_pkg_sha="$(shasum -a 256 "$live_pkg_file" | awk '{print $1}')"
    rm -f "$live_pkg_file"
    [[ "$pkg_http" == "200" && "$live_pkg_bytes" == "$pkg_bytes" ]] \
      || { printf 'appcast_publish=blocked reason=public_pkg_length_mismatch status=%s bytes=%s expected=%s\n' \
        "$pkg_http" "$live_pkg_bytes" "$pkg_bytes" >&2; return 1; }
    [[ "$live_pkg_sha" == "$pkg_sha" ]] \
      || { printf 'appcast_publish=blocked reason=public_pkg_sha256_mismatch expected=%s observed=%s\n' \
        "$pkg_sha" "$live_pkg_sha" >&2; return 1; }
    printf 'public_download=pass version=%s pkg_http=%s pkg_bytes=%s pkg_sha256=%s\n' \
      "$VERSION" "$pkg_http" "$live_pkg_bytes" "$live_pkg_sha"
  fi
}

transaction_id="${VERSION//./-}-$$-${RANDOM:-0}"

staging=""
cleanup() {
  if [[ -n "$staging" ]]; then
    ssh -o BatchMode=yes -o ConnectTimeout=20 "$REMOTE_HOST" \
      "rm -rf -- $(printf '%q' "$staging")" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

rollback_remote_transaction() {
  ssh -o BatchMode=yes -o ConnectTimeout=20 "$REMOTE_HOST" bash -s -- \
    "$REMOTE_PATH" "$REMOTE_ROOT" "$VERSION" "$transaction_id" <<'REMOTE_ROLLBACK'
set -euo pipefail

target_dir="$1"
remote_root="$2"
version="$3"
transaction_id="$4"
expected_dir="${remote_root%/}/infra/runtime/public-downloads"
[[ "$target_dir" == "$expected_dir" ]] || { echo "rollback=blocked reason=remote_path_not_allowed" >&2; exit 1; }
case "$target_dir" in
  /*) ;;
  *) echo "rollback=blocked reason=remote_path_not_absolute" >&2; exit 1 ;;
esac
case "$target_dir" in
  *[!A-Za-z0-9_./-]*|*..*|*/./*|*/../*) echo "rollback=blocked reason=remote_path_not_canonical" >&2; exit 1 ;;
esac
[[ "$transaction_id" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "rollback=blocked reason=invalid_transaction_id" >&2; exit 1; }
transaction_file="$target_dir/.graf-appcast-transaction-$transaction_id"
[[ -f "$transaction_file" ]] || { echo "appcast_rollback=not_needed"; exit 0; }
archive_installed="$(sed -n 's/^archive_installed=//p' "$transaction_file")"
deltas_installed="$(sed -n 's/^deltas_installed=//p' "$transaction_file")"
pkg_updated="$(sed -n 's/^pkg_updated=//p' "$transaction_file")"
pkg_backup="$(sed -n 's/^pkg_backup=//p' "$transaction_file")"
appcast_updated="$(sed -n 's/^appcast_updated=//p' "$transaction_file")"
appcast_backup="$(sed -n 's/^appcast_backup=//p' "$transaction_file")"
deltas_installed="${deltas_installed:-}"
pkg_updated="${pkg_updated:-0}"
pkg_backup="${pkg_backup:-none}"
[[ "$archive_installed" == 0 || "$archive_installed" == 1 ]] || { echo "rollback=blocked reason=invalid_transaction" >&2; exit 1; }
[[ "$pkg_updated" == 0 || "$pkg_updated" == 1 ]] || { echo "rollback=blocked reason=invalid_transaction" >&2; exit 1; }
[[ "$appcast_updated" == 0 || "$appcast_updated" == 1 ]] || { echo "rollback=blocked reason=invalid_transaction" >&2; exit 1; }
archive_target="$target_dir/GRAF-$version.zip"
pkg_target="$target_dir/graf.pkg"
appcast_target="$target_dir/graf-appcast.xml"
if [[ "$appcast_updated" == 1 ]]; then
  if [[ "$appcast_backup" != none ]]; then
    [[ "$appcast_backup" == "$target_dir/graf-appcast.xml.pre-v${version}-"* && -f "$appcast_backup" && ! -L "$appcast_backup" ]] || {
      echo "rollback=blocked reason=invalid_appcast_backup" >&2
      exit 1
    }
    rm -f -- "$appcast_target"
    mv -- "$appcast_backup" "$appcast_target"
  else
    rm -f -- "$appcast_target"
  fi
elif [[ "$appcast_backup" != none ]]; then
  [[ "$appcast_backup" == "$target_dir/graf-appcast.xml.pre-v${version}-"* && -f "$appcast_backup" && ! -L "$appcast_backup" ]] || {
    echo "rollback=blocked reason=invalid_appcast_backup" >&2
    exit 1
  }
  rm -f -- "$appcast_backup"
fi
if [[ "$pkg_updated" == 1 ]]; then
  if [[ "$pkg_backup" != none ]]; then
    [[ "$pkg_backup" == "$target_dir/graf.pkg.pre-v${version}-"* && -f "$pkg_backup" && ! -L "$pkg_backup" ]] || {
      echo "rollback=blocked reason=invalid_pkg_backup" >&2
      exit 1
    }
    rm -f -- "$pkg_target"
    mv -- "$pkg_backup" "$pkg_target"
  else
    rm -f -- "$pkg_target"
  fi
elif [[ "$pkg_backup" != none ]]; then
  [[ "$pkg_backup" == "$target_dir/graf.pkg.pre-v${version}-"* && -f "$pkg_backup" && ! -L "$pkg_backup" ]] || {
    echo "rollback=blocked reason=invalid_pkg_backup" >&2
    exit 1
  }
  rm -f -- "$pkg_backup"
fi
if [[ -n "$deltas_installed" ]]; then
  IFS=',' read -r -a rollback_deltas <<<"$deltas_installed"
  for delta_name in "${rollback_deltas[@]}"; do
    [[ -n "$delta_name" ]] || continue
    [[ "$delta_name" =~ ^GRAF-?${version//./\\.}-[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[1-9][0-9]*\.delta$ ]] || {
      echo "rollback=blocked reason=invalid_delta_name" >&2
      exit 1
    }
    rm -f -- "$target_dir/$delta_name"
  done
fi
if [[ "$archive_installed" == 1 ]]; then
  rm -f -- "$archive_target"
fi
rm -f -- "$transaction_file"
echo "appcast_rollback=pass version=$version"
REMOTE_ROLLBACK
}

finalize_remote_transaction() {
  ssh -o BatchMode=yes -o ConnectTimeout=20 "$REMOTE_HOST" bash -s -- \
    "$REMOTE_PATH" "$REMOTE_ROOT" "$transaction_id" <<'REMOTE_FINALIZE'
set -euo pipefail

target_dir="$1"
remote_root="$2"
transaction_id="$3"
expected_dir="${remote_root%/}/infra/runtime/public-downloads"
[[ "$target_dir" == "$expected_dir" ]] || { echo "finalize=blocked reason=remote_path_not_allowed" >&2; exit 1; }
case "$target_dir" in
  /*) ;;
  *) echo "finalize=blocked reason=remote_path_not_absolute" >&2; exit 1 ;;
esac
case "$target_dir" in
  *[!A-Za-z0-9_./-]*|*..*|*/./*|*/../*) echo "finalize=blocked reason=remote_path_not_canonical" >&2; exit 1 ;;
esac
[[ "$transaction_id" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "finalize=blocked reason=invalid_transaction_id" >&2; exit 1; }
rm -f -- "$target_dir/.graf-appcast-transaction-$transaction_id"
echo "appcast_transaction=finalized"
REMOTE_FINALIZE
}

staging="$(ssh -o BatchMode=yes -o ConnectTimeout=20 "$REMOTE_HOST" \
  'mktemp -d /tmp/graf-appcast-release.XXXXXX')"
[[ "$staging" == /tmp/graf-appcast-release.* ]] || fail "invalid_remote_staging_path"
scp -q -o BatchMode=yes -o ConnectTimeout=20 "$ARCHIVE" \
  "$REMOTE_HOST:$staging/GRAF-${VERSION}.zip"
if [[ ${#DELTAS[@]} -gt 0 ]]; then
  for delta_path in "${DELTAS[@]}"; do
    scp -q -o BatchMode=yes -o ConnectTimeout=20 "$delta_path" \
      "$REMOTE_HOST:$staging/$(basename "$delta_path")"
  done
fi
scp -q -o BatchMode=yes -o ConnectTimeout=20 "$APPCAST" \
  "$REMOTE_HOST:$staging/graf-appcast.xml"
if [[ -n "$PKG" ]]; then
  scp -q -o BatchMode=yes -o ConnectTimeout=20 "$PKG" \
    "$REMOTE_HOST:$staging/$pkg_name"
fi

ssh -o BatchMode=yes -o ConnectTimeout=20 "$REMOTE_HOST" bash -s -- \
  "$REMOTE_PATH" "$REMOTE_ROOT" "$VERSION" "GRAF-${VERSION}.zip" "$staging" "$transaction_id" "$pkg_name" "$delta_names_csv" <<'REMOTE'
set -euo pipefail
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

target_dir="$1"
remote_root="$2"
version="$3"
archive_name="$4"
staging="$5"
transaction_id="$6"
pkg_name="${7:-}"
delta_names_csv="${8:-}"
expected_dir="${remote_root%/}/infra/runtime/public-downloads"
[[ "$target_dir" == "$expected_dir" ]] || {
  echo "appcast_publish=blocked reason=remote_path_not_allowed" >&2
  exit 1
}
case "$target_dir" in
  /*) ;;
  *) echo "appcast_publish=blocked reason=remote_path_not_absolute" >&2; exit 1 ;;
esac
case "$target_dir" in
  *[!A-Za-z0-9_./-]*|*..*|*/./*|*/../*)
    echo "appcast_publish=blocked reason=remote_path_not_canonical" >&2
    exit 1
    ;;
esac
[[ "$transaction_id" =~ ^[A-Za-z0-9_-]+$ ]] || {
  echo "appcast_publish=blocked reason=invalid_transaction_id" >&2
  exit 1
}
lock_dir="$target_dir/.graf-appcast-publish.lock"
lock_owner="$lock_dir/pid"
if ! mkdir "$lock_dir" 2>/dev/null; then
  lock_pid="$(cat "$lock_owner" 2>/dev/null || true)"
  if [[ "$lock_pid" =~ ^[0-9]+$ ]] && ! kill -0 "$lock_pid" 2>/dev/null; then
    rm -rf -- "$lock_dir"
    mkdir "$lock_dir" 2>/dev/null || {
      echo "appcast_publish=blocked reason=remote_publication_in_progress" >&2
      exit 1
    }
  else
    echo "appcast_publish=blocked reason=remote_publication_in_progress" >&2
    exit 1
  fi
fi
printf '%s\n' "$$" >"$lock_owner"
lock_released=0
release_lock() {
  if [[ "$lock_released" == 0 ]]; then
    rm -f -- "$lock_owner"
    rmdir -- "$lock_dir" 2>/dev/null || true
    lock_released=1
  fi
}
archive_source="$staging/$archive_name"
appcast_source="$staging/graf-appcast.xml"
pkg_source=""
if [[ -n "$pkg_name" ]]; then
  [[ "$pkg_name" == "GRAF-${version}.pkg" ]] || {
    echo "appcast_publish=blocked reason=staged_pkg_invalid" >&2
    exit 1
  }
  pkg_source="$staging/$pkg_name"
fi
archive_target="$target_dir/$archive_name"
pkg_target="$target_dir/graf.pkg"
appcast_target="$target_dir/graf-appcast.xml"
transaction_file="$target_dir/.graf-appcast-transaction-$transaction_id"
archive_installed=0
deltas_installed=""
pkg_updated=0
pkg_backup="none"
appcast_updated=0
appcast_backup="none"
archive_temporary=""
delta_temporary=""
pkg_temporary=""
appcast_temporary=""
transaction_ok=0

write_transaction() {
  transaction_temporary="$(mktemp "$target_dir/.graf-transaction-${transaction_id}.XXXXXX")"
  printf 'version=%s\narchive_name=%s\narchive_installed=%s\ndeltas_installed=%s\npkg_updated=%s\npkg_backup=%s\nappcast_updated=%s\nappcast_backup=%s\n' \
    "$version" "$archive_name" "$archive_installed" "$deltas_installed" "$pkg_updated" "$pkg_backup" "$appcast_updated" "$appcast_backup" >"$transaction_temporary"
  mv -- "$transaction_temporary" "$transaction_file"
}

rollback_transaction_file() {
  stale_transaction="$1"
  [[ -f "$stale_transaction" && ! -L "$stale_transaction" ]] || {
    echo "rollback=blocked reason=invalid_transaction" >&2
    return 1
  }
  recorded_version="$(sed -n 's/^version=//p' "$stale_transaction")"
  recorded_archive_name="$(sed -n 's/^archive_name=//p' "$stale_transaction")"
  recorded_archive_installed="$(sed -n 's/^archive_installed=//p' "$stale_transaction")"
  recorded_deltas_installed="$(sed -n 's/^deltas_installed=//p' "$stale_transaction")"
  recorded_pkg_updated="$(sed -n 's/^pkg_updated=//p' "$stale_transaction")"
  recorded_pkg_backup="$(sed -n 's/^pkg_backup=//p' "$stale_transaction")"
  recorded_appcast_updated="$(sed -n 's/^appcast_updated=//p' "$stale_transaction")"
  recorded_appcast_backup="$(sed -n 's/^appcast_backup=//p' "$stale_transaction")"
  recorded_deltas_installed="${recorded_deltas_installed:-}"
  recorded_pkg_updated="${recorded_pkg_updated:-0}"
  recorded_pkg_backup="${recorded_pkg_backup:-none}"
  [[ "$recorded_version" =~ ^[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]+$ ]] || {
    echo "rollback=blocked reason=invalid_transaction" >&2
    return 1
  }
  [[ "$recorded_archive_name" == "GRAF-${recorded_version}.zip" ]] || {
    echo "rollback=blocked reason=invalid_transaction" >&2
    return 1
  }
  [[ "$recorded_archive_installed" == 0 || "$recorded_archive_installed" == 1 ]] || {
    echo "rollback=blocked reason=invalid_transaction" >&2
    return 1
  }
  [[ "$recorded_pkg_updated" == 0 || "$recorded_pkg_updated" == 1 ]] || {
    echo "rollback=blocked reason=invalid_transaction" >&2
    return 1
  }
  [[ "$recorded_appcast_updated" == 0 || "$recorded_appcast_updated" == 1 ]] || {
    echo "rollback=blocked reason=invalid_transaction" >&2
    return 1
  }
  recorded_archive_target="$target_dir/$recorded_archive_name"
  recorded_pkg_target="$target_dir/graf.pkg"
  recorded_appcast_target="$target_dir/graf-appcast.xml"
  if [[ "$recorded_appcast_updated" == 1 ]]; then
    if [[ "$recorded_appcast_backup" != none ]]; then
      [[ "$recorded_appcast_backup" == "$target_dir/graf-appcast.xml.pre-v${recorded_version}-"* \
         && -f "$recorded_appcast_backup" && ! -L "$recorded_appcast_backup" ]] || {
        echo "rollback=blocked reason=invalid_appcast_backup" >&2
        return 1
      }
      rm -f -- "$recorded_appcast_target"
      mv -- "$recorded_appcast_backup" "$recorded_appcast_target"
    else
      rm -f -- "$recorded_appcast_target"
    fi
  elif [[ "$recorded_appcast_backup" != none ]]; then
    [[ "$recorded_appcast_backup" == "$target_dir/graf-appcast.xml.pre-v${recorded_version}-"* \
       && -f "$recorded_appcast_backup" && ! -L "$recorded_appcast_backup" ]] || {
      echo "rollback=blocked reason=invalid_appcast_backup" >&2
      return 1
    }
    rm -f -- "$recorded_appcast_backup"
  fi
  if [[ "$recorded_pkg_updated" == 1 ]]; then
    if [[ "$recorded_pkg_backup" != none ]]; then
      [[ "$recorded_pkg_backup" == "$target_dir/graf.pkg.pre-v${recorded_version}-"* \
         && -f "$recorded_pkg_backup" && ! -L "$recorded_pkg_backup" ]] || {
        echo "rollback=blocked reason=invalid_pkg_backup" >&2
        return 1
      }
      rm -f -- "$recorded_pkg_target"
      mv -- "$recorded_pkg_backup" "$recorded_pkg_target"
    else
      rm -f -- "$recorded_pkg_target"
    fi
  elif [[ "$recorded_pkg_backup" != none ]]; then
    [[ "$recorded_pkg_backup" == "$target_dir/graf.pkg.pre-v${recorded_version}-"* \
       && -f "$recorded_pkg_backup" && ! -L "$recorded_pkg_backup" ]] || {
      echo "rollback=blocked reason=invalid_pkg_backup" >&2
      return 1
    }
    rm -f -- "$recorded_pkg_backup"
  fi
  if [[ -n "$recorded_deltas_installed" ]]; then
    IFS=',' read -r -a stale_deltas <<<"$recorded_deltas_installed"
    for stale_delta in "${stale_deltas[@]}"; do
      [[ -n "$stale_delta" ]] || continue
      [[ "$stale_delta" =~ ^GRAF-?${recorded_version//./\\.}-[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[1-9][0-9]*\.delta$ ]] || {
        echo "rollback=blocked reason=invalid_delta_name" >&2
        return 1
      }
      rm -f -- "$target_dir/$stale_delta"
    done
  fi
  if [[ "$recorded_archive_installed" == 1 ]]; then
    rm -f -- "$recorded_archive_target"
  fi
  rm -f -- "$stale_transaction"
}

recover_stale_transactions() {
  stale_transaction=""
  for stale_transaction in "$target_dir"/.graf-appcast-transaction-*; do
    [[ -f "$stale_transaction" ]] || continue
    rollback_transaction_file "$stale_transaction"
    echo "appcast_recovery=pass transaction=$(basename "$stale_transaction")"
  done
}

rollback() {
  status=$?
  set +e
  if [[ "$transaction_ok" == 0 ]]; then
    if [[ "$appcast_updated" == 1 ]]; then
      if [[ "$appcast_backup" != none && -f "$appcast_backup" ]]; then
        rm -f -- "$appcast_target"
        mv -- "$appcast_backup" "$appcast_target"
      else
        rm -f -- "$appcast_target"
      fi
    elif [[ "$appcast_backup" != none ]]; then
      rm -f -- "$appcast_backup"
    fi
    if [[ "$pkg_updated" == 1 ]]; then
      if [[ "$pkg_backup" != none && -f "$pkg_backup" ]]; then
        rm -f -- "$pkg_target"
        mv -- "$pkg_backup" "$pkg_target"
      else
        rm -f -- "$pkg_target"
      fi
    elif [[ "$pkg_backup" != none ]]; then
      rm -f -- "$pkg_backup"
    fi
    if [[ -n "$deltas_installed" ]]; then
      IFS=',' read -r -a cleanup_deltas <<<"$deltas_installed"
      for cleanup_delta in "${cleanup_deltas[@]}"; do
        [[ -n "$cleanup_delta" ]] || continue
        rm -f -- "$target_dir/$cleanup_delta"
      done
    fi
    if [[ "$archive_installed" == 1 ]]; then
      rm -f -- "$archive_target"
    fi
    [[ -n "$archive_temporary" ]] && rm -f -- "$archive_temporary"
    [[ -n "$delta_temporary" ]] && rm -f -- "$delta_temporary"
    [[ -n "$pkg_temporary" ]] && rm -f -- "$pkg_temporary"
    [[ -n "$appcast_temporary" ]] && rm -f -- "$appcast_temporary"
    rm -f -- "$transaction_file"
    rm -rf -- "$staging"
  fi
  release_lock
  exit "$status"
}
trap rollback EXIT

[[ -d "$target_dir" && ! -L "$target_dir" ]] || {
  echo "appcast_publish=blocked reason=remote_directory_invalid" >&2
  exit 1
}
[[ -f "$archive_source" && -s "$archive_source" ]] || {
  echo "appcast_publish=blocked reason=staged_archive_missing" >&2
  exit 1
}
[[ -f "$appcast_source" && -s "$appcast_source" ]] || {
  echo "appcast_publish=blocked reason=staged_appcast_missing" >&2
  exit 1
}
if [[ -n "$pkg_source" ]]; then
  [[ -f "$pkg_source" && -s "$pkg_source" ]] || {
    echo "appcast_publish=blocked reason=staged_pkg_missing" >&2
    exit 1
  }
fi

if [[ -n "$delta_names_csv" ]]; then
  IFS=',' read -r -a staged_deltas <<<"$delta_names_csv"
  for delta_name in "${staged_deltas[@]}"; do
    [[ "$delta_name" =~ ^GRAF-?${version//./\\.}-[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[1-9][0-9]*\.delta$ ]] || {
      echo "appcast_publish=blocked reason=staged_delta_invalid" >&2
      exit 1
    }
    [[ -f "$staging/$delta_name" && ! -L "$staging/$delta_name" && -s "$staging/$delta_name" ]] || {
      echo "appcast_publish=blocked reason=staged_delta_missing" >&2
      exit 1
    }
  done
fi

recover_stale_transactions
write_transaction

if [[ -e "$archive_target" ]]; then
  [[ -f "$archive_target" && ! -L "$archive_target" ]] || {
    echo "appcast_publish=blocked reason=remote_archive_invalid" >&2
    exit 1
  }
  cmp -s "$archive_source" "$archive_target" || {
    echo "appcast_publish=blocked reason=remote_archive_conflict" >&2
    exit 1
  }
  echo "appcast_archive=already_present"
else
  archive_temporary="$(mktemp "$target_dir/.graf-archive-${version}.XXXXXX")"
  install -m 0644 "$archive_source" "$archive_temporary"
  cmp -s "$archive_source" "$archive_temporary"
  archive_installed=1
  write_transaction
  mv -- "$archive_temporary" "$archive_target"
  archive_temporary=""
  echo "appcast_archive=installed"
fi

if [[ -n "$delta_names_csv" ]]; then
  IFS=',' read -r -a staged_deltas <<<"$delta_names_csv"
  for delta_name in "${staged_deltas[@]}"; do
    delta_source="$staging/$delta_name"
    delta_target="$target_dir/$delta_name"
    if [[ -e "$delta_target" ]]; then
      [[ -f "$delta_target" && ! -L "$delta_target" ]] || {
        echo "appcast_publish=blocked reason=remote_delta_invalid" >&2
        exit 1
      }
      cmp -s "$delta_source" "$delta_target" || {
        echo "appcast_publish=blocked reason=remote_delta_conflict" >&2
        exit 1
      }
      echo "appcast_delta=already_present name=$delta_name"
    else
      delta_temporary="$(mktemp "$target_dir/.graf-delta-${version}.XXXXXX")"
      install -m 0644 "$delta_source" "$delta_temporary"
      cmp -s "$delta_source" "$delta_temporary"
      if [[ -n "$deltas_installed" ]]; then
        deltas_installed="${deltas_installed},${delta_name}"
      else
        deltas_installed="$delta_name"
      fi
      write_transaction
      mv -- "$delta_temporary" "$delta_target"
      delta_temporary=""
      echo "appcast_delta=installed name=$delta_name"
    fi
  done
fi

if [[ -n "$pkg_source" ]]; then
  if [[ -L "$pkg_target" ]]; then
    echo "appcast_publish=blocked reason=remote_symlink" >&2
    exit 1
  fi
  if [[ -f "$pkg_target" ]] && cmp -s "$pkg_source" "$pkg_target"; then
    echo "pkg_installer=already_present"
  else
    if [[ -e "$pkg_target" ]]; then
      [[ -f "$pkg_target" && ! -L "$pkg_target" ]] || {
        echo "appcast_publish=blocked reason=remote_pkg_invalid" >&2
        exit 1
      }
      pkg_backup="$(mktemp "$target_dir/graf.pkg.pre-v${version}-XXXXXX")"
      cp -p "$pkg_target" "$pkg_backup"
      cmp -s "$pkg_target" "$pkg_backup"
      write_transaction
    fi
    pkg_temporary="$(mktemp "$target_dir/.graf-pkg-${version}.XXXXXX")"
    install -m 0644 "$pkg_source" "$pkg_temporary"
    cmp -s "$pkg_source" "$pkg_temporary"
    pkg_updated=1
    write_transaction
    mv -- "$pkg_temporary" "$pkg_target"
    pkg_temporary=""
    cmp -s "$pkg_source" "$pkg_target"
    echo "pkg_installer=installed"
    echo "pkg_backup=$pkg_backup"
  fi
fi

if [[ -L "$archive_target" || -L "$appcast_target" ]]; then
  echo "appcast_publish=blocked reason=remote_symlink" >&2
  exit 1
fi
if [[ -f "$appcast_target" ]] && cmp -s "$appcast_source" "$appcast_target"; then
  write_transaction
  rm -rf -- "$staging"
  transaction_ok=1
  echo "appcast_feed=already_present"
  echo "appcast_transaction=$transaction_id"
  exit 0
fi

if [[ -e "$appcast_target" ]]; then
  [[ -f "$appcast_target" && ! -L "$appcast_target" ]] || {
    echo "appcast_publish=blocked reason=remote_appcast_invalid" >&2
    exit 1
  }
  appcast_backup="$(mktemp "$target_dir/graf-appcast.xml.pre-v${version}-XXXXXX")"
  cp -p "$appcast_target" "$appcast_backup"
  cmp -s "$appcast_target" "$appcast_backup"
  write_transaction
fi
appcast_temporary="$(mktemp "$target_dir/.graf-appcast-${version}.XXXXXX")"
install -m 0644 "$appcast_source" "$appcast_temporary"
cmp -s "$appcast_source" "$appcast_temporary"
appcast_updated=1
write_transaction
mv -- "$appcast_temporary" "$appcast_target"
appcast_temporary=""
cmp -s "$appcast_source" "$appcast_target"
rm -rf -- "$staging"
transaction_ok=1
echo "appcast_feed=installed"
echo "appcast_backup=$appcast_backup"
echo "appcast_transaction=$transaction_id"
REMOTE

if ! verify_public_feed; then
  if rollback_remote_transaction; then
    printf 'appcast_publish=rolled_back reason=public_feed_verification_failed version=%s\n' "$VERSION" >&2
  else
    printf 'appcast_publish=rollback_failed reason=public_feed_verification_failed version=%s host=%s path=%s\n' \
      "$VERSION" "$REMOTE_HOST" "$REMOTE_PATH" >&2
  fi
  exit 1
fi
if ! finalize_remote_transaction; then
  if rollback_remote_transaction; then
    printf 'appcast_publish=rolled_back reason=transaction_finalize_failed version=%s\n' "$VERSION" >&2
  else
    printf 'appcast_publish=rollback_failed reason=transaction_finalize_failed version=%s host=%s path=%s\n' \
      "$VERSION" "$REMOTE_HOST" "$REMOTE_PATH" >&2
  fi
  exit 1
fi
if [[ -n "$PKG" ]]; then
  printf 'appcast_publish=pass version=%s archive_bytes=%s archive_sha256=%s appcast_sha256=%s deltas=%s pkg_bytes=%s pkg_sha256=%s host=%s path=%s\n' \
    "$VERSION" "$archive_bytes" "$archive_sha" "$appcast_sha" "$delta_count" "$pkg_bytes" "$pkg_sha" "$REMOTE_HOST" "$REMOTE_PATH"
else
  printf 'appcast_publish=pass version=%s archive_bytes=%s archive_sha256=%s appcast_sha256=%s deltas=%s host=%s path=%s\n' \
    "$VERSION" "$archive_bytes" "$archive_sha" "$appcast_sha" "$delta_count" "$REMOTE_HOST" "$REMOTE_PATH"
fi
