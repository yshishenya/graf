#!/usr/bin/env sh
set -eu
export COPYFILE_DISABLE=1

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
MACOS_DIR=$(CDPATH='' cd -- "$SCRIPT_DIR/../.." && pwd)
REPO_ROOT=$(git -C "$MACOS_DIR" rev-parse --show-toplevel)

VERSION=${GRAF_VERSION:-}
APP_BUNDLE=${GRAF_UPDATE_APP_BUNDLE:-$MACOS_DIR/RecApp/.build/GRAF.app}
PREVIOUS_APP_BUNDLE=${GRAF_PREVIOUS_APP_BUNDLE:-}
PREVIOUS_APP_ARCHIVE=${GRAF_PREVIOUS_APP_ARCHIVE:-}
RELEASE_NOTES=${GRAF_UPDATE_RELEASE_NOTES:-}
RELEASE_NOTES_EN=${GRAF_UPDATE_RELEASE_NOTES_EN:-}
DOWNLOAD_BASE_URL=${GRAF_UPDATE_DOWNLOAD_BASE_URL:-}
REQUIRE_RELEASE_PROVENANCE=${GRAF_REQUIRE_RELEASE_PROVENANCE:-0}
RELEASE_BRANCH=master
OUTPUT_DIR=$REPO_ROOT/apps/macos/.build/updates
VALIDATOR="$MACOS_DIR/Scripts/validate-app-updates.sh"
DERIVE_PUBLIC_KEY="$SCRIPT_DIR/derive-sparkle-public-key.swift"
RELEASE_SIGNING_COMMON="$SCRIPT_DIR/release-signing-common.sh"
UPDATE_SIGNING_MANIFEST="$MACOS_DIR/Installer/UpdateSigningKey.json"
RELEASE_SIGNING_KEYCHAIN_ATTESTATION=${GRAF_RELEASE_SIGNING_KEYCHAIN_ATTESTATION:-}
RELEASE_SIGNING_CUSTODY_STATE=not-checked
ARTIFACTS="$SCRIPT_DIR/release-artifacts.py"
VERIFY_ONLY=0
case "${1:-}" in
  '') [ "$#" = 0 ] || exit 64 ;;
  --verify-only) [ "$#" = 1 ] || exit 64; VERIFY_ONLY=1 ;;
  *) echo "usage: $0 [--verify-only]" >&2; exit 64 ;;
esac

fail() {
  echo "app-update preparation failed: $*" >&2
  exit 1
}

version_is_greater() {
  awk -v new="$1" -v old="$2" 'BEGIN {
    split(new, n, "."); split(old, o, ".");
    for (i = 1; i <= 4; i++) {
      if ((n[i] + 0) > (o[i] + 0)) exit 0;
      if ((n[i] + 0) < (o[i] + 0)) exit 1;
    }
    exit 1;
  }'
}

assert_calver() {
  version=$1
  label=$2
  printf '%s\n' "$version" | awk -F. '
    NF != 4 { exit 1 }
    $1 !~ /^[0-9][0-9][0-9][0-9]$/ || $1 + 0 < 2020 { exit 1 }
    $2 !~ /^[0-9][0-9]$/ || $2 + 0 < 1 || $2 + 0 > 12 { exit 1 }
    $3 !~ /^[0-9][0-9]$/ || $3 + 0 < 1 || $3 + 0 > 31 { exit 1 }
    $4 !~ /^[0-9]+$/ || $4 + 0 < 1 { exit 1 }
  ' || fail "$label is not numeric CalVer"
  calendar_date=${version%.*}
  parsed_date=$(LC_ALL=C /bin/date -j -f '%Y.%m.%d' "$calendar_date" '+%Y.%m.%d' 2>/dev/null || true)
  [ "$parsed_date" = "$calendar_date" ] || fail "$label contains an invalid calendar date"
}

[ -n "$VERSION" ] || fail "GRAF_VERSION=YYYY.MM.DD.N is required"
assert_calver "$VERSION" "GRAF_VERSION"

case "${GRAF_MANUAL_TRUST_BOOTSTRAP:-0}" in
  ''|0) ;;
  *) fail "Sparkle trust-generation bootstrap cannot stage an ordinary appcast" ;;
esac
[ -z "${GRAF_SPARKLE_PRIVATE_KEY_FILE:-}" ] ||
  fail "legacy arbitrary private-file input is forbidden"
[ -z "${GRAF_SPARKLE_KEYCHAIN_ACCOUNT:-}" ] ||
  fail "legacy Keychain-account override is forbidden"
[ -r "$RELEASE_SIGNING_COMMON" ] || fail "release-signing trust helper is missing"
# shellcheck source=release-signing-common.sh
. "$RELEASE_SIGNING_COMMON"

OUTPUT_PARENT=$(dirname -- "$OUTPUT_DIR")
mkdir -p "$OUTPUT_PARENT"
LOCK_DIR="$OUTPUT_PARENT/.graf-update-staging.lock"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  fail "another release staging attempt is already in progress"
fi
WORK_DIR="$OUTPUT_PARENT/.graf-update-$VERSION-$$"
BACKUP_DIR="$OUTPUT_PARENT/.graf-update-backup-$$"
IDENTITY_FILE="$OUTPUT_PARENT/.graf-update-identity-$$.json"
cleanup_staging() {
  status=$?
  trap - EXIT HUP INT TERM
  if [ ! -e "$OUTPUT_DIR" ] && [ -d "$BACKUP_DIR" ]; then
    mv "$BACKUP_DIR" "$OUTPUT_DIR" 2>/dev/null || true
  fi
  rm -rf "$WORK_DIR"
  rm -f "$IDENTITY_FILE" "$IDENTITY_FILE.current"
  rmdir "$LOCK_DIR" 2>/dev/null || true
  exit "$status"
}
trap cleanup_staging EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

case "$REQUIRE_RELEASE_PROVENANCE" in
  0|1) ;;
  *) fail "GRAF_REQUIRE_RELEASE_PROVENANCE must be 0 or 1" ;;
esac
if [ "$REQUIRE_RELEASE_PROVENANCE" = "1" ]; then
  export GRAF_REQUIRE_PUBLIC_UPDATE_TRUST=1
  [ -z "$(git -C "$REPO_ROOT" status --porcelain --untracked-files=all)" ] ||
    fail "release provenance requires a clean worktree"

  HEAD_SHA=$(git -C "$REPO_ROOT" rev-parse HEAD)
  REMOTE_BRANCH_SHA=$(git -C "$REPO_ROOT" ls-remote --heads origin "refs/heads/$RELEASE_BRANCH" |
    awk 'NR == 1 { print $1 }')
  [ -n "$REMOTE_BRANCH_SHA" ] ||
    fail "release provenance could not resolve origin/$RELEASE_BRANCH"
  [ "$HEAD_SHA" = "$REMOTE_BRANCH_SHA" ] ||
    fail "release provenance requires HEAD to match origin/$RELEASE_BRANCH"

  RELEASE_TAG="v$VERSION"
  LOCAL_TAG_SHA=$(git -C "$REPO_ROOT" rev-parse "refs/tags/$RELEASE_TAG^{}" 2>/dev/null || true)
  [ "$LOCAL_TAG_SHA" = "$HEAD_SHA" ] ||
    fail "release provenance requires exact tag $RELEASE_TAG at HEAD"
  REMOTE_TAG_REFS=$(git -C "$REPO_ROOT" ls-remote origin \
    "refs/tags/$RELEASE_TAG" "refs/tags/$RELEASE_TAG^{}")
  REMOTE_TAG_SHA=$(printf '%s\n' "$REMOTE_TAG_REFS" | awk '
    $2 ~ /\^\{\}$/ { peeled = $1 }
    NR == 1 { direct = $1 }
    END { if (peeled != "") print peeled; else print direct }
  ')
  [ "$REMOTE_TAG_SHA" = "$HEAD_SHA" ] ||
    fail "release provenance requires published tag $RELEASE_TAG at HEAD"
fi

[ -d "$APP_BUNDLE" ] || fail "GRAF_UPDATE_APP_BUNDLE is missing"
[ "$(basename -- "$APP_BUNDLE")" = "GRAF.app" ] || fail "update bundle must be named GRAF.app"
[ -d "$PREVIOUS_APP_BUNDLE" ] || fail "GRAF_PREVIOUS_APP_BUNDLE is required for same-identity and monotonic-version validation"
[ -f "$RELEASE_NOTES" ] || fail "GRAF_UPDATE_RELEASE_NOTES must name an existing Russian release-notes file"
[ -n "$DOWNLOAD_BASE_URL" ] || fail "GRAF_UPDATE_DOWNLOAD_BASE_URL is required"
case "$DOWNLOAD_BASE_URL" in
  https://*) ;;
  *) fail "GRAF_UPDATE_DOWNLOAD_BASE_URL must use HTTPS" ;;
esac
case "$DOWNLOAD_BASE_URL" in
  *"@"*|*"?"*|*"#"*) fail "download base URL must be public and credential-free" ;;
esac
DOWNLOAD_LOCATION=${DOWNLOAD_BASE_URL#https://}
DOWNLOAD_AUTHORITY=${DOWNLOAD_LOCATION%%/*}
[ -n "$DOWNLOAD_AUTHORITY" ] || fail "download base URL must contain a host"
DOWNLOAD_BASE_URL=${DOWNLOAD_BASE_URL%/}

release_signing_require_active_manifest "$UPDATE_SIGNING_MANIFEST" || exit 1
if [ "$REQUIRE_RELEASE_PROVENANCE" = "1" ]; then
  [ -n "$RELEASE_SIGNING_KEYCHAIN_ATTESTATION" ] ||
    fail "release provenance requires a safe Keychain attestation"
  release_signing_require_keychain_attestation "$RELEASE_SIGNING_KEYCHAIN_ATTESTATION" "v$VERSION" "$HEAD_SHA" || exit 1
  RELEASE_SIGNING_CUSTODY_STATE=ready
fi

grep -Eq '[А-Яа-яЁё]' "$RELEASE_NOTES" || fail "release notes must contain Russian user-facing text"
if [ -z "$RELEASE_NOTES_EN" ]; then
  case "$RELEASE_NOTES" in
    *.md)
      SIBLING_RELEASE_NOTES_EN="${RELEASE_NOTES%.md}.en.md"
      if [ -f "$SIBLING_RELEASE_NOTES_EN" ]; then
        RELEASE_NOTES_EN="$SIBLING_RELEASE_NOTES_EN"
      fi
      ;;
  esac
fi
if [ -n "$RELEASE_NOTES_EN" ]; then
  [ -f "$RELEASE_NOTES_EN" ] || fail "GRAF_UPDATE_RELEASE_NOTES_EN must name an existing English release-notes file"
  grep -Eq '[A-Za-z]' "$RELEASE_NOTES_EN" || fail "English release notes must contain user-facing English text"
  if grep -Eq '[А-Яа-яЁё]' "$RELEASE_NOTES_EN"; then
    fail "English release notes must not contain Cyrillic text"
  fi
fi

APP_INFO_PLIST="$APP_BUNDLE/Contents/Info.plist"
APP_VERSION=$(/usr/bin/plutil -extract CFBundleVersion raw -o - "$APP_INFO_PLIST")
APP_FEED_URL=$(/usr/bin/plutil -extract SUFeedURL raw -o - "$APP_INFO_PLIST" 2>/dev/null || true)
APP_PUBLIC_KEY=$(/usr/bin/plutil -extract SUPublicEDKey raw -o - "$APP_INFO_PLIST" 2>/dev/null || true)
[ "$APP_VERSION" = "$VERSION" ] || fail "GRAF_VERSION differs from the app bundle version"
[ -n "$APP_FEED_URL" ] || fail "GRAF.app is updater-disabled; build it with complete trusted update configuration"
[ "$APP_FEED_URL" = "$DOWNLOAD_BASE_URL/graf-appcast.xml" ] || fail "app feed URL and staged download base URL disagree"
[ -n "$APP_PUBLIC_KEY" ] || fail "GRAF.app does not contain SUPublicEDKey"
release_signing_require_matching_public_key "$APP_PUBLIC_KEY" "$RELEASE_SIGNING_PUBLIC_KEY" "GRAF.app SUPublicEDKey" || exit 1

SPARKLE_BIN_DIR="$MACOS_DIR/.build/artifacts/sparkle/Sparkle/bin"
GENERATE_APPCAST="$SPARKLE_BIN_DIR/generate_appcast"
GENERATE_KEYS="$SPARKLE_BIN_DIR/generate_keys"
SIGN_UPDATE="$SPARKLE_BIN_DIR/sign_update"
[ -x "$GENERATE_APPCAST" ] || fail "official pinned Sparkle generate_appcast tool was not found"
[ -x "$GENERATE_KEYS" ] || fail "official pinned Sparkle generate_keys tool was not found"
[ -x "$SIGN_UPDATE" ] || fail "official pinned Sparkle sign_update tool was not found"
[ -f "$DERIVE_PUBLIC_KEY" ] || fail "Sparkle public-key derivation helper is missing"
[ -x "$VALIDATOR" ] || fail "validate-app-updates.sh is missing or not executable"

release_signing_select_signer || exit 1
if ! SIGNING_PUBLIC_KEY=$(release_signing_derive_signer_public_key "$GENERATE_KEYS" "$DERIVE_PUBLIC_KEY" 2>/dev/null); then
  fail "could not derive the selected Sparkle signing public key"
fi
release_signing_require_matching_public_key "$SIGNING_PUBLIC_KEY" "$RELEASE_SIGNING_PUBLIC_KEY" "selected Sparkle signing key" || exit 1
release_signing_require_matching_public_key "$SIGNING_PUBLIC_KEY" "$APP_PUBLIC_KEY" "selected Sparkle signing key" || exit 1

"$VALIDATOR" "$APP_BUNDLE" "$PREVIOUS_APP_BUNDLE"


set -- stage-identity --app "$APP_BUNDLE" --previous "$PREVIOUS_APP_BUNDLE" \
  --notes "$RELEASE_NOTES" --version "$VERSION" --url "$DOWNLOAD_BASE_URL" \
  --public "$REQUIRE_RELEASE_PROVENANCE"
if [ -n "${GRAF_RELEASE_INPUT_CONTEXT:-}" ]; then
  set -- "$@" --context "$GRAF_RELEASE_INPUT_CONTEXT"
fi
python3 "$ARTIFACTS" "$@" > "$IDENTITY_FILE"

list_appcast_deltas() {
  python3 - "$1" "$VERSION" <<'PY'
import re
import sys
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree

appcast_path, version = sys.argv[1:3]
raw = Path(appcast_path).read_bytes()
if b"\x00" in raw or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
    raise SystemExit("forbidden XML construct in appcast")
root = ElementTree.fromstring(raw)

def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]

items = []
for node in root.iter():
    if local(node.tag) != "item":
        continue
    ver = next(((c.text or "").strip() for c in node if local(c.tag) == "version"), "")
    if ver == version:
        items.append(node)
if len(items) != 1:
    raise SystemExit(f"expected one item for {version}, got {len(items)}")
deltas_nodes = [c for c in items[0] if local(c.tag) == "deltas"]
if len(deltas_nodes) > 1:
    raise SystemExit("multiple sparkle:deltas blocks")
if not deltas_nodes:
    raise SystemExit(0)
name_re = re.compile(rf"GRAF-?{re.escape(version)}-[0-9]{{4}}\.[0-9]{{2}}\.[0-9]{{2}}\.[1-9][0-9]*\.delta")
rows = []
for enc in [c for c in deltas_nodes[0] if local(c.tag) == "enclosure"]:
    name = urlparse(enc.attrib.get("url", "")).path.rsplit("/", 1)[-1]
    sig = next((v for k, v in enc.attrib.items() if local(k) == "edSignature"), "")
    if not name_re.fullmatch(name) or not sig or sig.startswith("-") or any(c.isspace() for c in name + sig):
        raise SystemExit(f"invalid delta entry: {name}")
    rows.append((name, sig))
for name, sig in sorted(rows):
    print(f"{name}\t{sig}")
PY
}

verify_prepared_update() {
  prepared_dir=$1
  archive_path="$prepared_dir/GRAF-$VERSION.zip"
  appcast_path="$prepared_dir/graf-appcast.xml"
  "$VALIDATOR" "$APP_BUNDLE" "$PREVIOUS_APP_BUNDLE" "$archive_path" "$appcast_path"
  appcast_signature=$(xmllint --xpath \
    "string((//*[local-name()='item' and *[local-name()='version' and normalize-space(text())='$VERSION']]/*[local-name()='enclosure'])/@*[local-name()='edSignature'])" \
    "$appcast_path")
  "$SIGN_UPDATE" --verify --account "$RELEASE_SIGNING_SIGNER_ACCOUNT" "$appcast_path" >/dev/null 2>&1 || fail "appcast signature verification failed"
  "$SIGN_UPDATE" --verify --account "$RELEASE_SIGNING_SIGNER_ACCOUNT" "$archive_path" "$appcast_signature" >/dev/null 2>&1 || fail "archive signature verification failed"
  delta_rows=$(list_appcast_deltas "$appcast_path") || fail "could not inspect appcast delta entries"
  if [ -n "$delta_rows" ]; then
    printf '%s\n' "$delta_rows" | while IFS='	' read -r delta_name delta_signature; do
      [ -n "$delta_name" ] || continue
      delta_path="$prepared_dir/$delta_name"
      [ -f "$delta_path" ] && [ ! -L "$delta_path" ] || fail "staged delta file is missing: $delta_name"
      "$SIGN_UPDATE" --verify --account "$RELEASE_SIGNING_SIGNER_ACCOUNT" "$delta_path" "$delta_signature" </dev/null >/dev/null 2>&1 ||
        fail "delta signature verification failed: $delta_name"
    done
  fi
}

if [ -e "$OUTPUT_DIR/GRAF-$VERSION.zip" ]; then
  python3 "$ARTIFACTS" stage-check "$OUTPUT_DIR" "$IDENTITY_FILE"
  if [ "$REQUIRE_RELEASE_PROVENANCE" = 1 ]; then
    release_signing_require_keychain_attestation \
      "$OUTPUT_DIR/GRAF-$VERSION-signing-attestation.json" "v$VERSION" "$HEAD_SHA" || exit 1
  fi
  verify_prepared_update "$OUTPUT_DIR"
  python3 "$ARTIFACTS" sync-dir "$OUTPUT_PARENT"
  echo "app-update artifacts reused: version=$VERSION published=no"
  exit 0
fi

[ "$VERIFY_ONLY" = 0 ] || fail "prepared version is missing; verification cannot create or replace it"

if [ -d "$OUTPUT_DIR" ]; then
  EXISTING_APPCAST="$OUTPUT_DIR/graf-appcast.xml"
  [ -f "$EXISTING_APPCAST" ] || fail "existing staging directory is missing graf-appcast.xml"
  xmllint --noout "$EXISTING_APPCAST" 2>/dev/null || fail "existing staged appcast XML is malformed"
  EXISTING_VERSION_COUNT=$(xmllint --xpath "count(//*[local-name()='item']/*[local-name()='version'])" "$EXISTING_APPCAST")
  index=1
  while [ "$index" -le "$EXISTING_VERSION_COUNT" ]; do
    EXISTING_VERSION=$(xmllint --xpath "string((//*[local-name()='item']/*[local-name()='version'])[$index])" "$EXISTING_APPCAST")
    assert_calver "$EXISTING_VERSION" "existing staged appcast version"
    version_is_greater "$VERSION" "$EXISTING_VERSION" || fail "GRAF_VERSION must exceed every existing staged appcast version"
    index=$((index + 1))
  done
fi


mkdir -p "$WORK_DIR"
if [ -d "$OUTPUT_DIR" ]; then
  ditto "$OUTPUT_DIR" "$WORK_DIR"
fi

ARCHIVE_NAME="GRAF-$VERSION.zip"
ARCHIVE_PATH="$WORK_DIR/$ARCHIVE_NAME"
NOTES_PATH="$WORK_DIR/GRAF-$VERSION.md"
APPCAST_PATH="$WORK_DIR/graf-appcast.xml"
[ ! -e "$ARCHIVE_PATH" ] || fail "staged archive for version $VERSION already exists"

ditto -c -k --sequesterRsrc --keepParent "$APP_BUNDLE" "$ARCHIVE_PATH"
cp "$RELEASE_NOTES" "$NOTES_PATH"
if [ -n "$RELEASE_NOTES_EN" ]; then
  cp "$RELEASE_NOTES_EN" "$WORK_DIR/GRAF-$VERSION.en.md"
fi

MAXIMUM_DELTAS=0
COPIED_PREVIOUS_ARCHIVE=
HAD_OLD_UPDATES=0
[ ! -d "$WORK_DIR/old_updates" ] || HAD_OLD_UPDATES=1
if [ -n "$PREVIOUS_APP_ARCHIVE" ]; then
  [ -f "$PREVIOUS_APP_ARCHIVE" ] && [ ! -L "$PREVIOUS_APP_ARCHIVE" ] ||
    fail "GRAF_PREVIOUS_APP_ARCHIVE must be a regular file"
  PREVIOUS_BUNDLE_VERSION=$(/usr/bin/plutil -extract CFBundleVersion raw -o - "$PREVIOUS_APP_BUNDLE/Contents/Info.plist" 2>/dev/null || true)
  assert_calver "$PREVIOUS_BUNDLE_VERSION" "GRAF_PREVIOUS_APP_BUNDLE version"
  version_is_greater "$VERSION" "$PREVIOUS_BUNDLE_VERSION" ||
    fail "GRAF_PREVIOUS_APP_ARCHIVE version must precede GRAF_VERSION"
  PREVIOUS_ARCHIVE_VERSION=$(unzip -p "$PREVIOUS_APP_ARCHIVE" GRAF.app/Contents/Info.plist 2>/dev/null |
    /usr/bin/plutil -extract CFBundleVersion raw -o - - 2>/dev/null || true)
  [ "$PREVIOUS_ARCHIVE_VERSION" = "$PREVIOUS_BUNDLE_VERSION" ] ||
    fail "GRAF_PREVIOUS_APP_ARCHIVE version differs from GRAF_PREVIOUS_APP_BUNDLE"
  PREV_INFO_SHA=$(unzip -p "$PREVIOUS_APP_ARCHIVE" GRAF.app/Contents/Info.plist 2>/dev/null | shasum -a 256 | awk '{print $1}')
  PREV_EXEC_SHA=$(unzip -p "$PREVIOUS_APP_ARCHIVE" GRAF.app/Contents/MacOS/GRAF 2>/dev/null | shasum -a 256 | awk '{print $1}')
  PREV_RES_SHA=$(unzip -p "$PREVIOUS_APP_ARCHIVE" GRAF.app/Contents/_CodeSignature/CodeResources 2>/dev/null | shasum -a 256 | awk '{print $1}')
  [ "$PREV_INFO_SHA" = "$(shasum -a 256 "$PREVIOUS_APP_BUNDLE/Contents/Info.plist" | awk '{print $1}')" ] ||
    fail "GRAF_PREVIOUS_APP_ARCHIVE Info.plist differs from GRAF_PREVIOUS_APP_BUNDLE"
  [ "$PREV_EXEC_SHA" = "$(shasum -a 256 "$PREVIOUS_APP_BUNDLE/Contents/MacOS/GRAF" | awk '{print $1}')" ] ||
    fail "GRAF_PREVIOUS_APP_ARCHIVE executable differs from GRAF_PREVIOUS_APP_BUNDLE"
  [ "$PREV_RES_SHA" = "$(shasum -a 256 "$PREVIOUS_APP_BUNDLE/Contents/_CodeSignature/CodeResources" | awk '{print $1}')" ] ||
    fail "GRAF_PREVIOUS_APP_ARCHIVE code resources differ from GRAF_PREVIOUS_APP_BUNDLE"
  PREVIOUS_ARCHIVE_STAGED="$WORK_DIR/GRAF-$PREVIOUS_BUNDLE_VERSION.zip"
  if [ ! -e "$PREVIOUS_ARCHIVE_STAGED" ]; then
    cp "$PREVIOUS_APP_ARCHIVE" "$PREVIOUS_ARCHIVE_STAGED"
    COPIED_PREVIOUS_ARCHIVE="$PREVIOUS_ARCHIVE_STAGED"
  else
    cmp -s "$PREVIOUS_APP_ARCHIVE" "$PREVIOUS_ARCHIVE_STAGED" ||
      fail "existing staged predecessor archive differs from GRAF_PREVIOUS_APP_ARCHIVE"
  fi
  MAXIMUM_DELTAS=3
fi

"$GENERATE_APPCAST" \
  --account "$RELEASE_SIGNING_SIGNER_ACCOUNT" \
  --download-url-prefix "$DOWNLOAD_BASE_URL/" \
  --embed-release-notes \
  --versions "$VERSION" \
  --maximum-deltas "$MAXIMUM_DELTAS" \
  --maximum-versions 3 \
  -o "$APPCAST_PATH" \
  "$WORK_DIR" >/dev/null 2>&1 || fail "could not generate the signed appcast"

if [ -n "$COPIED_PREVIOUS_ARCHIVE" ]; then
  rm -f "$COPIED_PREVIOUS_ARCHIVE"
fi
if [ "$HAD_OLD_UPDATES" = 0 ] && [ -d "$WORK_DIR/old_updates" ]; then
  rm -rf "$WORK_DIR/old_updates"
fi

verify_prepared_update "$WORK_DIR"
DELTA_COUNT=0
DELTA_ROWS=$(list_appcast_deltas "$APPCAST_PATH") || fail "could not inspect appcast delta entries"
DELTA_NAMES=$(printf '%s\n' "$DELTA_ROWS" | awk -F '\t' 'NF >= 1 { print $1 }')
if [ -n "$DELTA_NAMES" ]; then
  DELTA_COUNT=$(printf '%s\n' "$DELTA_NAMES" | grep -c . || true)
fi
(
  cd "$WORK_DIR"
  set -- "$ARCHIVE_NAME" graf-appcast.xml
  if [ -n "$DELTA_NAMES" ]; then
    for delta_name in $DELTA_NAMES; do
      set -- "$@" "$delta_name"
    done
  fi
  shasum -a 256 "$@" > "GRAF-$VERSION.sha256"
)
if [ "$REQUIRE_RELEASE_PROVENANCE" = 1 ]; then
  cp "$RELEASE_SIGNING_KEYCHAIN_ATTESTATION" "$WORK_DIR/GRAF-$VERSION-signing-attestation.json"
  /usr/bin/plutil -replace workflow -string sign-graf-app-update-local "$WORK_DIR/GRAF-$VERSION-signing-attestation.json"
  release_signing_require_keychain_attestation "$WORK_DIR/GRAF-$VERSION-signing-attestation.json" "v$VERSION" "$HEAD_SHA" || exit 1
fi
# Re-evaluate inputs after signing; a changing input never becomes a reusable result.
python3 "$ARTIFACTS" "$@" > "$IDENTITY_FILE.current"
cmp -s "$IDENTITY_FILE" "$IDENTITY_FILE.current" || fail "release inputs changed during preparation"
rm -f "$IDENTITY_FILE.current"
python3 "$ARTIFACTS" stage-save "$WORK_DIR" "$IDENTITY_FILE"

if [ -d "$OUTPUT_DIR" ]; then
  mv "$OUTPUT_DIR" "$BACKUP_DIR"
fi
if ! mv "$WORK_DIR" "$OUTPUT_DIR"; then
  if [ -d "$BACKUP_DIR" ]; then
    mv "$BACKUP_DIR" "$OUTPUT_DIR" || true
  fi
  fail "could not replace staged output; the prior staging directory was retained when possible"
fi
python3 "$ARTIFACTS" sync-dir "$OUTPUT_PARENT"
rm -rf "$BACKUP_DIR"
rm -f "$IDENTITY_FILE"
rmdir "$LOCK_DIR" 2>/dev/null || fail "could not release the staging lock"
trap - EXIT HUP INT TERM

ARCHIVE_LENGTH=$(stat -f '%z' "$OUTPUT_DIR/$ARCHIVE_NAME")
echo "app-update artifacts staged: version=$VERSION archive=$ARCHIVE_NAME bytes=$ARCHIVE_LENGTH deltas=$DELTA_COUNT appcast=graf-appcast.xml key_id=$RELEASE_SIGNING_KEY_ID signer=$RELEASE_SIGNING_SIGNER_MODE custody=$RELEASE_SIGNING_CUSTODY_STATE output=$OUTPUT_DIR published=no"
