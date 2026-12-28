from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from twobrain_rec_server.meeting_detection.redaction import forbidden_content_findings

SERVER_CANDIDATE_MIN_SCORE = 4
DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
EXE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. -]{0,115}\.exe$", re.IGNORECASE)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

NON_TARGET_SUPPRESSIONS = {
    "browser_bundle",
    "audio_utility",
    "system_service",
    "media_player",
    "audio_editor",
    "game",
    "screen_recorder",
    "known_non_target",
    "workspace_upload_disabled",
}


@dataclass(slots=True)
class CandidateAggregate:
    platform: str
    bundle_id: str | None
    display_name: str | None
    signing_team_id: str | None = None
    version_samples: list[str] = field(default_factory=list)
    candidate_score: int = 0
    candidate_reasons: set[str] = field(default_factory=set)
    suppression_reasons: set[str] = field(default_factory=set)
    stable_observation_count: int = 0
    reporting_installation_count: int = 1
    manual_record_nearby_count: int = 0
    calendar_or_join_hint_count: int = 0
    user_remembered_count: int = 0


@dataclass(slots=True)
class GlobalCandidateAggregate:
    platform: str
    candidate_kind: str
    candidate_key: str
    display_name: str | None
    signing_team_id: str | None = None
    publisher_cert_sha256: str | None = None
    executable_name: str | None = None
    candidate_score: int = 0
    candidate_reasons: set[str] = field(default_factory=set)
    stable_observation_count: int = 0
    manual_record_nearby_count: int = 0
    calendar_or_join_hint_count: int = 0
    user_remembered_count: int = 0


def is_safe_bare_domain(domain: Any) -> bool:
    if not isinstance(domain, str):
        return False
    lowered = domain.strip().lower()
    if not lowered or len(lowered) > 200 or ".." in lowered or IPV4_RE.match(lowered):
        return False
    if not DOMAIN_RE.match(lowered):
        return False
    return not forbidden_content_findings(lowered)


def upload_allowed(rollup: dict[str, Any]) -> bool:
    return (
        rollup.get("identityMode") == "raw_candidate_allowed"
        and rollup.get("uploadEligibility") == "server_candidate_upload"
        and int(rollup.get("candidateScore", 0)) >= SERVER_CANDIDATE_MIN_SCORE
        and bool(rollup.get("bundleId"))
        and bool(rollup.get("displayName"))
        and not is_explicit_non_target(rollup.get("suppressionReasons", []))
    )


def browser_domain_upload_allowed(rollup: dict[str, Any]) -> bool:
    return (
        rollup.get("identityMode") == "raw_candidate_allowed"
        and rollup.get("uploadEligibility") == "server_candidate_upload"
        and int(rollup.get("candidateScore", 0)) >= SERVER_CANDIDATE_MIN_SCORE
        and is_safe_bare_domain(rollup.get("domain"))
        and not is_explicit_non_target(rollup.get("suppressionReasons", []))
    )


def windows_publisher_upload_allowed(rollup: dict[str, Any]) -> bool:
    exe = rollup.get("executableName")
    cert = str(rollup.get("publisherCertSha256") or "").lower()
    publisher = str(rollup.get("publisherSubject") or "").strip()
    display = str(rollup.get("displayName") or "").strip()
    return (
        rollup.get("identityMode") == "raw_candidate_allowed"
        and rollup.get("uploadEligibility") == "server_candidate_upload"
        and int(rollup.get("candidateScore", 0)) >= SERVER_CANDIDATE_MIN_SCORE
        and isinstance(exe, str)
        and bool(EXE_NAME_RE.match(exe))
        and bool(SHA256_RE.match(cert))
        and 2 <= len(publisher) <= 160
        and not forbidden_content_findings(publisher)
        and 1 <= len(display) <= 80
        and not forbidden_content_findings(display)
        and not is_explicit_non_target(rollup.get("suppressionReasons", []))
    )


def is_explicit_non_target(suppression_reasons: list[str] | tuple[str, ...] | set[str]) -> bool:
    return bool(set(suppression_reasons) & NON_TARGET_SUPPRESSIONS)


def aggregate_unknown_native_rollups(rollups: list[dict[str, Any]]) -> list[CandidateAggregate]:
    aggregates: dict[tuple[str, str | None], CandidateAggregate] = {}
    for rollup in rollups:
        if not upload_allowed(rollup):
            continue
        key = (str(rollup.get("platform", "macos")), rollup.get("bundleId"))
        aggregate = aggregates.setdefault(
            key,
            CandidateAggregate(
                platform=key[0],
                bundle_id=rollup.get("bundleId"),
                display_name=rollup.get("displayName"),
                signing_team_id=rollup.get("signingTeamId"),
            ),
        )
        aggregate.candidate_score = max(aggregate.candidate_score, int(rollup.get("candidateScore", 0)))
        aggregate.candidate_reasons.update(rollup.get("candidateReasons", []))
        aggregate.suppression_reasons.update(rollup.get("suppressionReasons", []))
        aggregate.stable_observation_count += int(rollup.get("stableObservationCount", 0))
        aggregate.manual_record_nearby_count += int(rollup.get("manualRecordNearbyCount", 0))
        aggregate.calendar_or_join_hint_count += int(rollup.get("calendarOrJoinHintCount", 0))
        aggregate.user_remembered_count += int(rollup.get("userRememberedCount", 0))
        version = rollup.get("version")
        if version and version not in aggregate.version_samples and len(aggregate.version_samples) < 10:
            aggregate.version_samples.append(str(version))
    return list(aggregates.values())


def aggregate_unknown_browser_domain_rollups(
    rollups: list[dict[str, Any]],
) -> list[GlobalCandidateAggregate]:
    aggregates: dict[str, GlobalCandidateAggregate] = {}
    for rollup in rollups:
        if not browser_domain_upload_allowed(rollup):
            continue
        domain = str(rollup["domain"]).strip().lower()
        aggregate = aggregates.setdefault(
            domain,
            GlobalCandidateAggregate(
                platform="browser",
                candidate_kind="unknown_browser_domain",
                candidate_key=domain,
                display_name=domain[:80],
            ),
        )
        aggregate.candidate_score = max(aggregate.candidate_score, int(rollup.get("candidateScore", 0)))
        aggregate.candidate_reasons.update(rollup.get("candidateReasons", []))
        aggregate.stable_observation_count += int(rollup.get("stableObservationCount", 0))
        aggregate.manual_record_nearby_count += int(rollup.get("manualRecordNearbyCount", 0))
        aggregate.calendar_or_join_hint_count += int(rollup.get("calendarOrJoinHintCount", 0))
        aggregate.user_remembered_count += int(rollup.get("userRememberedCount", 0))
    return list(aggregates.values())


def aggregate_unknown_windows_publisher_rollups(
    rollups: list[dict[str, Any]],
) -> list[GlobalCandidateAggregate]:
    aggregates: dict[str, GlobalCandidateAggregate] = {}
    for rollup in rollups:
        if not windows_publisher_upload_allowed(rollup):
            continue
        exe = str(rollup["executableName"]).strip()
        cert = str(rollup["publisherCertSha256"]).strip().lower()
        publisher = str(rollup["publisherSubject"]).strip()
        display = str(rollup["displayName"]).strip()[:80]
        key = f"{exe.lower()}|{cert}"
        aggregate = aggregates.setdefault(
            key,
            GlobalCandidateAggregate(
                platform="windows",
                candidate_kind="unknown_windows_publisher",
                candidate_key=key,
                display_name=display,
                signing_team_id=publisher[:160],
                publisher_cert_sha256=cert,
                executable_name=exe[:120],
            ),
        )
        aggregate.candidate_score = max(aggregate.candidate_score, int(rollup.get("candidateScore", 0)))
        aggregate.candidate_reasons.update(rollup.get("candidateReasons", []))
        aggregate.stable_observation_count += int(rollup.get("stableObservationCount", 0))
        aggregate.manual_record_nearby_count += int(rollup.get("manualRecordNearbyCount", 0))
        aggregate.calendar_or_join_hint_count += int(rollup.get("calendarOrJoinHintCount", 0))
        aggregate.user_remembered_count += int(rollup.get("userRememberedCount", 0))
    return list(aggregates.values())
