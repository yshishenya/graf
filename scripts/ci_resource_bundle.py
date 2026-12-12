"""Verify pinned CI resources without downloading anything.

The manifest is the trusted list (version, platform, size, SHA-256). The
revocation register wins over it. A consumer verifies local bytes and refuses
on any mismatch; it never falls back to a network download. Extraction is
checked for absolute paths, parent segments, links and devices before any file
is written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tarfile
import zipfile


NAME = re.compile(r"[a-z0-9][a-z0-9._-]{1,63}")
SHA256 = re.compile(r"[0-9a-f]{64}")
MANIFEST_KEYS = {"schema_version", "resources"}
RESOURCE_KEYS = {"name", "version", "os", "arch", "url", "sha256", "size", "archive", "license"}
REQUIRED = {"name", "version", "os", "arch", "url", "sha256", "size"}


class Refused(Exception):
    """A closed, data-free refusal reason."""


def load(path, kind):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"{kind}_unreadable") from exc
    if not isinstance(data, dict):
        raise Refused(f"{kind}_invalid")
    return data


def validate_manifest(manifest):
    if set(manifest) != MANIFEST_KEYS or manifest.get("schema_version") != 1:
        raise Refused("manifest_invalid")
    resources = manifest.get("resources")
    if not isinstance(resources, list):
        raise Refused("manifest_invalid")
    seen = set()
    for row in resources:
        if not isinstance(row, dict) or not REQUIRED <= set(row) or not set(row) <= RESOURCE_KEYS:
            raise Refused("resource_invalid")
        if not isinstance(row["name"], str) or not NAME.fullmatch(row["name"]) or row["name"] in seen:
            raise Refused("resource_name_invalid")
        seen.add(row["name"])
        if row["os"] != "linux" or row["arch"] not in {"amd64", "arm64"}:
            raise Refused("resource_platform_invalid")
        if not isinstance(row["version"], str) or not row["version"] or len(row["version"]) > 128:
            raise Refused("resource_version_invalid")
        if not isinstance(row["url"], str) or not row["url"].startswith("https://"):
            raise Refused("resource_url_invalid")
        if not isinstance(row["sha256"], str) or not SHA256.fullmatch(row["sha256"]):
            raise Refused("resource_hash_invalid")
        if not isinstance(row["size"], int) or isinstance(row["size"], bool) or not 1 <= row["size"]:
            raise Refused("resource_size_invalid")
        if "archive" in row and row["archive"] not in {"tar.gz", "zip", "deb", "binary"}:
            raise Refused("resource_archive_invalid")
        if "license" in row and not isinstance(row["license"], str):
            raise Refused("resource_license_invalid")
    return resources


def validate_revoked(revoked):
    if not isinstance(revoked, dict) or set(revoked) != {"schema_version", "revoked"}:
        raise Refused("revoked_invalid")
    if revoked.get("schema_version") != 1 or not isinstance(revoked.get("revoked"), list):
        raise Refused("revoked_invalid")
    digests = set()
    for row in revoked["revoked"]:
        if not isinstance(row, dict) or not {"sha256"} <= set(row) or not set(row) <= {"sha256", "reason"}:
            raise Refused("revoked_invalid")
        if not isinstance(row["sha256"], str) or not SHA256.fullmatch(row["sha256"]):
            raise Refused("revoked_invalid")
        digests.add(row["sha256"])
    return digests


def digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def select(resources, os_name, arch):
    chosen = [row for row in resources if row["os"] == os_name and row["arch"] == arch]
    if not chosen:
        raise Refused("no_resources_for_profile")
    return chosen


def verify_resource(row, folder, revoked):
    if row["sha256"] in revoked:
        raise Refused("resource_revoked")
    path = Path(folder) / row["name"]
    if path.is_symlink() or not path.is_file():
        raise Refused("resource_missing")
    if path.stat().st_size != row["size"]:
        raise Refused("resource_size_mismatch")
    if digest(path) != row["sha256"]:
        raise Refused("resource_hash_mismatch")
    return path


def safe_members(archive, declared=None):
    """Return member names after refusing anything that could escape the folder.

    The manifest's declared archive format wins over the file suffix: a zip
    resource may be stored under a name without `.zip`.
    """
    names = []
    try:
        return _safe_members(archive, names, declared)
    except (tarfile.TarError, zipfile.BadZipFile, OSError, EOFError) as exc:
        raise Refused("archive_unreadable") from exc


def _safe_members(archive, names, declared):
    if declared == "zip" or (declared is None and archive.suffix == ".zip"):
        with zipfile.ZipFile(archive) as bundle:
            for info in bundle.infolist():
                name = info.filename
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise Refused("archive_link")
                if info.is_dir() and name in {".", "./"}:
                    continue  # ordinary root-directory entry
                names.append(name)
    else:
        with tarfile.open(archive) as bundle:
            for member in bundle.getmembers():
                if not (member.isfile() or member.isdir()):
                    raise Refused("archive_link")
                if member.isdir() and member.name in {".", "./"}:
                    continue  # ordinary root-directory entry
                names.append(member.name)
    for name in names:
        parts = Path(name).parts
        if Path(name).is_absolute() or ".." in parts or not parts:
            raise Refused("archive_path_invalid")
    return names


def verify(manifest_path, revoked_path, os_name, arch, folder):
    manifest = load(manifest_path, "manifest")
    resources = validate_manifest(manifest)
    revoked = validate_revoked(load(revoked_path, "revoked"))
    chosen = select(resources, os_name, arch)
    verified = []
    for row in chosen:
        path = verify_resource(row, folder, revoked)
        if row.get("archive") in {"tar.gz", "zip"}:
            safe_members(path, row["archive"])
        verified.append((row["name"], row["version"], row["sha256"]))
    return verified


def plan(manifest_path, revoked_path, os_name, arch):
    resources = validate_manifest(load(manifest_path, "manifest"))
    revoked = validate_revoked(load(revoked_path, "revoked"))
    chosen = select(resources, os_name, arch)
    for row in chosen:
        if row["sha256"] in revoked:
            raise Refused("resource_revoked")
    return [
        {
            "name": row["name"],
            "version": row["version"],
            "url": row["url"],
            "sha256": row["sha256"],
            "size": row["size"],
            "archive": row.get("archive", "binary"),
        }
        for row in chosen
    ]


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--revoked", type=Path, required=True)
    parser.add_argument("--os", default="linux")
    parser.add_argument("--arch", default="amd64")
    parser.add_argument("--bundle-dir", type=Path, default=Path("."))
    parser.add_argument("--require-resources", action="store_true")
    parser.add_argument("--plan", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.plan:
            rows = plan(args.manifest, args.revoked, args.os, args.arch)
            if args.require_resources and not rows:
                raise Refused("manifest_empty")
            print(json.dumps(rows, ensure_ascii=False, sort_keys=True))
            return 0
        verified = verify(args.manifest, args.revoked, args.os, args.arch, args.bundle_dir)
        if args.require_resources and not verified:
            raise Refused("manifest_empty")
    except Refused as exc:
        print(f"ci_resource_bundle: refused: {exc}", file=sys.stderr)
        return 1
    for name, version, sha in verified:
        print(f"resource_verified={name} version={version} sha256={sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
