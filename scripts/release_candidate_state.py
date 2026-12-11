#!/usr/bin/env python3
"""Record and verify one ready-to-deploy release candidate.

A release prepares a candidate before anyone decides to deploy it.  The record
this module writes binds every input the deployment later trusts: the exact
source and base SHA, the candidate and decision records, the authoritative full
CI evidence, the prepared macOS artifacts and the preparation environment.
``verify`` refuses before any production action when one of those inputs moved,
disappeared or aged past the policy, so a stale candidate can never be deployed
silently.  It never rebuilds, re-tags or mutates the records it checks.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import platform
import re
import subprocess
import sys

SCHEMA_VERSION = 1
SHA_RE = re.compile(r"[0-9a-f]{40}")
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
MAX_AGE = dt.timedelta(hours=24)


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def read(path: pathlib.Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"release-state: cannot read {path}: {exc}")
    if not isinstance(value, dict):
        raise SystemExit(f"release-state: {path} is not a JSON object")
    return value


def fail(reason: str) -> None:
    raise SystemExit(f"release-state: {reason}")


def tool_version(argv: list[str]) -> str:
    try:
        result = subprocess.run(argv, capture_output=True, text=True, check=False)
    except OSError:
        return "unavailable"
    text = (result.stdout or result.stderr).strip().splitlines()
    return text[0][:120] if text else "unknown"


def environment_identity() -> dict:
    return {
        "host_platform": platform.platform(),
        "python": platform.python_version(),
        "docker": tool_version(["docker", "--version"]),
        "notary_profile": os.environ.get("GRAF_NOTARY_PROFILE", "graf-notary"),
    }


def artifact_digest(path: pathlib.Path | None, label: str) -> str | None:
    if path is None:
        return None
    if not path.is_file():
        fail(f"prepared {label} is missing: {path}")
    return sha256(path)


def image_record(values: list[str] | None) -> dict[str, str]:
    """The prepared server image identities, when they were built ahead.

    Preparation may build the two application images for the exact SHA; the
    snapshot then records their digests.  The deployment host still compares
    them with its own cache before any service moves, so a snapshot without
    images keeps the previous behaviour and never claims they were prepared.
    """
    images: dict[str, str] = {}
    for value in values or []:
        name, separator, digest = value.partition("=")
        if not separator or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) or not DIGEST_RE.fullmatch(digest):
            fail(f"image record must look like name=sha256:<digest>, got {value}")
        if name in images:
            fail(f"image record repeats {name}")
        images[name] = digest
    return images


ASSET_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def draft_asset_record(values: list[str] | None) -> dict[str, str]:
    """Files on the draft release, by asset name, each with its digest.

    F302/T007: preparation signs the app update and uploads it to the draft
    release, so the deploy only has to publish.  The snapshot binds every draft
    file; the deploy refuses when a file was added, removed or replaced.
    """
    assets: dict[str, str] = {}
    for value in values or []:
        name, separator, digest = value.partition("=")
        if not separator or not ASSET_NAME_RE.fullmatch(name) or not DIGEST_RE.fullmatch(digest):
            fail(f"draft asset must look like name=sha256:<digest>, got {value}")
        if name in assets:
            fail(f"draft asset record repeats {name}")
        assets[name] = digest
    return assets


def local_asset_paths(values: list[str] | None) -> dict[str, pathlib.Path]:
    paths: dict[str, pathlib.Path] = {}
    for value in values or []:
        name, separator, path = value.partition("=")
        if not separator or not ASSET_NAME_RE.fullmatch(name) or not path:
            fail(f"local asset must look like name=path, got {value}")
        if name in paths:
            fail(f"local asset repeats {name}")
        paths[name] = pathlib.Path(path)
    return paths


def check_local_assets(expected: dict[str, str], values: list[str] | None, moment: str) -> None:
    """The signed files the publish step later serves must be the draft bytes."""
    for name, path in local_asset_paths(values).items():
        if name not in expected:
            fail(f"local asset {name} is not on the prepared draft release")
        if not path.is_file() or sha256(path) != expected[name]:
            fail(f"local signed file {name} differs from the draft release {moment}: {path}")


def write(args: argparse.Namespace) -> int:
    candidate = pathlib.Path(args.candidate)
    evidence = pathlib.Path(args.evidence)
    decision = pathlib.Path(args.decision)
    candidate_data = read(candidate)
    decision_data = read(decision)
    source_sha = str(candidate_data.get("source_sha", "")).lower()
    if not SHA_RE.fullmatch(source_sha) or source_sha != args.source_sha.lower():
        fail("candidate source SHA differs from the requested exact SHA")
    if decision_data.get("source_sha") != source_sha or decision_data.get("status") != "go":
        fail("decision record does not grant go for this candidate")
    if not evidence.is_file():
        fail(f"authoritative full evidence is missing: {evidence}")
    draft_assets = draft_asset_record(args.draft_asset)
    if args.local_asset and not draft_assets:
        fail("local signed files were named but no draft release files were recorded")
    check_local_assets(draft_assets, args.local_asset, "at preparation")
    record = {
        "schema_version": SCHEMA_VERSION,
        "created_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "version": args.version,
        "source_sha": source_sha,
        "images": image_record(args.image),
        "draft_assets": draft_assets,
        "candidate_path": str(candidate.resolve()),
        "candidate_digest": sha256(candidate),
        "decision_path": str(decision.resolve()),
        "decision_digest": sha256(decision),
        "evidence_path": str(evidence.resolve()),
        "evidence_digest": sha256(evidence),
        "app_zip_digest": artifact_digest(pathlib.Path(args.app_zip) if args.app_zip else None, "app ZIP"),
        "app_pkg_digest": artifact_digest(pathlib.Path(args.app_pkg) if args.app_pkg else None, "installer PKG"),
        "environment": environment_identity(),
        "max_age_hours": int(MAX_AGE.total_seconds() // 3600),
    }
    destination = pathlib.Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, destination)
    print(f"release_state=written path={destination} source={source_sha}")
    return 0


def verify(args: argparse.Namespace) -> int:
    record_path = pathlib.Path(args.output)
    if not record_path.is_file():
        fail(f"ready-candidate snapshot is missing: {record_path} (run the preparation step first)")
    record = read(record_path)
    if record.get("schema_version") != SCHEMA_VERSION:
        fail("ready-candidate snapshot has an unsupported schema")
    source_sha = str(record.get("source_sha", "")).lower()
    if not SHA_RE.fullmatch(source_sha) or source_sha != args.source_sha.lower():
        fail("ready-candidate snapshot belongs to another source SHA")
    if record.get("version") != args.version:
        fail("ready-candidate snapshot belongs to another release version")
    created = dt.datetime.fromisoformat(str(record["created_at"]).replace("Z", "+00:00"))
    age = dt.datetime.now(dt.timezone.utc) - created
    if age > MAX_AGE:
        fail(f"ready-candidate snapshot is stale: {age} old, limit {MAX_AGE}")
    for field in ("candidate_digest", "decision_digest", "evidence_digest"):
        if not DIGEST_RE.fullmatch(str(record.get(field, ""))):
            fail(f"ready-candidate snapshot has no valid {field}")
    candidate = pathlib.Path(record["candidate_path"])
    decision = pathlib.Path(record["decision_path"])
    evidence = pathlib.Path(record["evidence_path"])
    for path, field in ((candidate, "candidate_digest"), (decision, "decision_digest"), (evidence, "evidence_digest")):
        if not path.is_file():
            fail(f"prepared input disappeared: {path}")
        if sha256(path) != record[field]:
            fail(f"prepared input changed after preparation: {path}")
    if read(decision).get("status") != "go" or read(decision).get("source_sha") != source_sha:
        fail("decision record no longer grants go for this source SHA")
    for field, label in (("app_zip_digest", "app ZIP"), ("app_pkg_digest", "installer PKG")):
        expected = record.get(field)
        if expected is None:
            continue
        if not args.app_zip and not args.app_pkg:
            continue
        path = pathlib.Path(args.app_zip if field == "app_zip_digest" and args.app_zip else args.app_pkg)
        if not path.is_file() or sha256(path) != expected:
            fail(f"prepared {label} changed after preparation: {path}")
    if args.require_environment and record.get("environment") != environment_identity():
        fail("preparation environment differs from the deployment environment")
    prepared_draft = record.get("draft_assets") or {}
    draft_state = str(len(prepared_draft))
    if prepared_draft and args.server_inputs_only:
        # The deployment script re-checks the snapshot for the server inputs
        # only: it never publishes the app.  The release driver checks the draft
        # files itself in deploy:ready and again right before un-drafting.
        draft_state = "deferred_to_driver"
    elif prepared_draft:
        # The draft was signed during preparation, so the deploy publishes it as
        # it is.  The live draft must hold exactly the recorded files: an extra,
        # missing or replaced file means someone touched it after preparation.
        if not args.draft_asset:
            fail("the prepared draft release was not checked: pass its live files with --draft-asset")
        live = draft_asset_record(args.draft_asset)
        if live != prepared_draft:
            changed = sorted(set(live) ^ set(prepared_draft) | {n for n in live if live.get(n) != prepared_draft.get(n)})
            fail("draft release files changed after preparation: " + ", ".join(changed))
        check_local_assets(prepared_draft, args.local_asset, "after preparation")
    print(
        f"release_state=ready source={source_sha} version={args.version} "
        f"age_seconds={int(age.total_seconds())} images={len(record.get('images') or {})} "
        f"draft_assets={draft_state}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=pathlib.Path)
    commands = parser.add_subparsers(dest="command", required=True)
    write_parser = commands.add_parser("write")
    write_parser.add_argument("--version", required=True)
    write_parser.add_argument("--source-sha", required=True)
    write_parser.add_argument("--candidate", required=True)
    write_parser.add_argument("--decision", required=True)
    write_parser.add_argument("--evidence", required=True)
    write_parser.add_argument("--image", action="append")
    write_parser.add_argument("--app-zip")
    write_parser.add_argument("--app-pkg")
    write_parser.add_argument("--draft-asset", action="append")
    write_parser.add_argument("--local-asset", action="append")
    verify_parser = commands.add_parser("verify")
    verify_parser.add_argument("--version", required=True)
    verify_parser.add_argument("--source-sha", required=True)
    verify_parser.add_argument("--require-environment", action="store_true")
    verify_parser.add_argument("--app-zip")
    verify_parser.add_argument("--app-pkg")
    verify_parser.add_argument("--draft-asset", action="append")
    verify_parser.add_argument("--local-asset", action="append")
    verify_parser.add_argument("--server-inputs-only", action="store_true")
    args = parser.parse_args(argv)
    return write(args) if args.command == "write" else verify(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyError as exc:
        print(f"release-state: snapshot is missing field {exc}", file=sys.stderr)
        raise SystemExit(1)
