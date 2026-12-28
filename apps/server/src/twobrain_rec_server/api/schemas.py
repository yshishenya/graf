from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    StringConstraints,
    field_validator,
    model_validator,
)

from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.domain.languages import (
    current_ui_lang,
    normalize_transcription_language,
)
from twobrain_rec_server.domain.speaker_turns import talk_time_label as _default_talk_time_label
from twobrain_rec_server.domain.statuses import (
    CustodyMetadataSafety,
    CustodyNormalUserAction,
    CustodyOwner,
    CustodyProcessingState,
    CustodyRetryClass,
    CustodyState,
    CustodyUploadState,
    DeletionArtifactState,
    DeletionControlScope,
    DeletionReasonCode,
    DeletionState,
    LocalPurgeTaskState,
    LocalPurgeTaskType,
    MediaRevisionSourceKind,
    MediaRevisionStatus,
    MeetingStatus,
    ProcessingStatus,
    SyncConflictState,
    TrackRole,
    UploadSessionStatus,
    UploadStrategy,
)


class HealthResponse(BaseModel):
    status: str = "ok"


class ReadyResponse(BaseModel):
    status: str


class ReadyDetailResponse(BaseModel):
    status: str
    checks: dict[str, str]


class ProblemCustodyExtension(BaseModel):
    owner: CustodyOwner
    retry_class: CustodyRetryClass
    normal_user_action: CustodyNormalUserAction
    metadata_safety: CustodyMetadataSafety = CustodyMetadataSafety.METADATA_ONLY


class Problem(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    code: str
    detail: str | None = None
    request_id: str | None = None
    custody_owner: CustodyOwner | None = None
    retry_class: CustodyRetryClass | None = None
    normal_user_action: CustodyNormalUserAction | None = None
    metadata_safety: CustodyMetadataSafety | None = None
    custody: ProblemCustodyExtension | None = None


SafeClientText = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[^\x00-\x1f\x7f]+$")
]


class MeetingTitleSource(StrEnum):
    USER_CONFIRMED = "user_confirmed"
    CALENDAR = "calendar"
    BROWSER_TAB = "browser_tab"
    WINDOW_TITLE = "window_title"
    AI_GENERATED = "ai_generated"
    APP_CONTEXT = "app_context"
    GENERIC = "generic"
    UPLOAD_PROVIDED = "upload_provided"
    FILE_NAME_DERIVED = "file_name_derived"
    LEGACY_UNKNOWN = "legacy_unknown"


class DesktopMeetingTitleSource(StrEnum):
    USER_CONFIRMED = "user_confirmed"
    BROWSER_TAB = "browser_tab"
    WINDOW_TITLE = "window_title"
    APP_CONTEXT = "app_context"
    GENERIC = "generic"
    UNKNOWN = "unknown"


LegacyMeetingTitleSource = Literal["user", "user_or_generic", "unknown"]


class CalendarMatchDecisionIntent(StrEnum):
    AUTOMATIC = "automatic"
    USER_SELECTED = "user_selected"
    USER_DECLINED = "user_declined"


class CalendarMatchAttemptState(StrEnum):
    MATCHED_AUTO = "matched_auto"
    MATCHED_USER = "matched_user"
    PROVISIONAL_PRESTART = "provisional_prestart"
    AMBIGUOUS = "ambiguous"
    NO_CONTEXT = "no_context"
    SKIPPED_PRIVATE = "skipped_private"
    SKIPPED_ALL_DAY = "skipped_all_day"
    SKIPPED_STALE_CALENDAR = "skipped_stale_calendar"
    CALENDAR_UNAVAILABLE = "calendar_unavailable"
    DECLINED_BY_USER = "declined_by_user"


class CalendarContextState(StrEnum):
    MATCHED_AUTO = "matched_auto"
    MATCHED_USER = "matched_user"
    AMBIGUOUS = "ambiguous"
    NO_CONTEXT = "no_context"
    SKIPPED_PRIVATE = "skipped_private"
    SKIPPED_ALL_DAY = "skipped_all_day"
    SKIPPED_STALE_CALENDAR = "skipped_stale_calendar"
    CALENDAR_UNAVAILABLE = "calendar_unavailable"
    SKIPPED_OFFLINE_OR_UNKNOWN = "skipped_offline_or_unknown"
    SKIPPED_MANUAL_UPLOAD = "skipped_manual_upload"
    DECLINED_BY_USER = "declined_by_user"
    CLEARED_BY_USER = "cleared_by_user"
    DELETED = "deleted"
    LEGACY_LINKED = "legacy_linked"


class CalendarContextConfidence(StrEnum):
    HIGH = "high"
    SELECTED = "selected"
    AMBIGUOUS = "ambiguous"
    NONE = "none"


class CalendarContextDecisionSource(StrEnum):
    AUTOMATIC = "automatic"
    USER = "user"
    SYSTEM_SKIP = "system_skip"
    LEGACY = "legacy"


class CalendarContextReasonCode(StrEnum):
    SINGLE_FRESH_CANDIDATE = "single_fresh_candidate"
    PROVIDER_FAMILY_DISAMBIGUATED = "provider_family_disambiguated"
    MULTIPLE_TIME_CANDIDATES = "multiple_time_candidates"
    BACK_TO_BACK_BOUNDARY = "back_to_back_boundary"
    NO_MATCHING_EVENT = "no_matching_event"
    WEAK_EVENT_SIGNAL = "weak_event_signal"
    PRIVATE_FREE_BUSY_SKIPPED = "private_free_busy_skipped"
    ALL_DAY_SKIPPED = "all_day_skipped"
    SELECTED_SOURCE_STALE = "selected_source_stale"
    LATEST_SYNC_FAILED = "latest_sync_failed"
    CALENDAR_NOT_CONNECTED = "calendar_not_connected"
    CALENDAR_NOT_SELECTED = "calendar_not_selected"
    CALENDAR_UNAVAILABLE = "calendar_unavailable"
    MANUAL_UPLOAD_SKIPPED = "manual_upload_skipped"
    OFFLINE_OR_UNKNOWN_SKIPPED = "offline_or_unknown_skipped"
    PRESTART_NOT_REACHED = "prestart_not_reached"
    USER_SELECTED = "user_selected"
    USER_DECLINED = "user_declined"
    USER_CLEARED = "user_cleared"
    MEETING_DELETED = "meeting_deleted"


class CalendarContextRosterState(StrEnum):
    AVAILABLE = "available"
    NOT_AVAILABLE = "not_available"
    HIDDEN = "hidden"


class PreviousRecurringMeetingReadiness(StrEnum):
    NOTES_READY = "notes_ready"
    TRANSCRIPT_READY = "transcript_ready"
    PROCESSING = "processing"
    UNAVAILABLE = "unavailable"


class CalendarProviderPreset(BaseModel):
    provider_family: str
    label: str
    adapter_family: Literal["caldav", "rich_api", "ews", "google_api"]
    supported: bool
    runtime_available: bool = False
    capability_state: dict[str, str] = Field(default_factory=dict)


class CalendarProviderListResponse(BaseModel):
    providers: list[CalendarProviderPreset] = Field(default_factory=list)


class ConnectCalendarSourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_family: str
    auth_mode: Literal["app_password", "manual_url"]
    display_label: str | None = Field(default=None, max_length=160)
    caldav_url: str | None = Field(default=None, max_length=1000)
    username: str | None = Field(default=None, max_length=240)
    credential_input: str | None = None
    selected_provider_calendar_ids: list[str] = Field(default_factory=list)


class SelectCalendarsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selected_provider_calendar_ids: list[str] = Field(default_factory=list)


class CalendarSourceSummary(BaseModel):
    source_id: UUID | None = None
    provider_family: str | None = None
    provider_label: str | None = None
    connection_state: str | None = None
    credential_state: str | None = None
    sync_state: str | None = None
    selected_calendar_count: int = 0
    sync_horizon_end: datetime | None = None
    last_successful_sync_at: datetime | None = None
    safe_error_code: str | None = None


class ExternalCalendarSummary(BaseModel):
    calendar_id: str
    display_label: str
    selected: bool
    color: str | None = None
    visibility: str = "available"


class CalendarSourceListResponse(BaseModel):
    sources: list[CalendarSourceSummary] = Field(default_factory=list)


class CalendarSourceResponse(BaseModel):
    source: CalendarSourceSummary
    calendars: list[ExternalCalendarSummary] = Field(default_factory=list)


class CalendarSyncResponse(BaseModel):
    source_id: UUID
    sync_state: str
    accepted: bool
    event_count: int = 0
    safe_error_code: str | None = None


class CalendarDisconnectResponse(BaseModel):
    source_id: UUID
    connection_state: Literal["disconnected"]
    credentials_purged: bool
    unmatched_future_cache_purged: bool
    external_revoke: Literal[
        "confirmed", "not_supported", "pending", "failed", "not_applicable"
    ] = "not_supported"
    matched_context_retention: Literal["meeting_retention_policy"] = "meeting_retention_policy"


class CalendarJoinTargetResponse(BaseModel):
    event_id: UUID
    provider_family: str
    https_url: str


class CalendarSeriesRecording(BaseModel):
    meeting_id: UUID


class CalendarSeriesEvent(BaseModel):
    event_id: UUID
    series_key: str | None
    is_recurring: bool
    title: str
    starts_at: datetime | None
    ends_at: datetime | None
    all_day: bool
    cancelled: bool
    open_meeting_available: bool
    recordings: list[CalendarSeriesRecording] = Field(default_factory=list)
    recordings_partial: bool = False
    temporal_state: Literal["upcoming", "ongoing", "history"] | None = None


class CalendarOverviewResponse(BaseModel):
    cards: list[CalendarSeriesEvent]
    partial: bool
    coverage_range: dict[str, str]
    next_cursor: str | None


class CalendarSeriesOccurrencesResponse(BaseModel):
    occurrences: list[CalendarSeriesEvent]
    partial: bool
    coverage_range: dict[str, str]
    coverage_note: str
    next_cursor: str | None


class CalendarEventSummary(BaseModel):
    is_recurring: bool = False
    all_day: bool = False
    event_id: UUID
    provider_family: str
    starts_at: datetime
    ends_at: datetime
    title: str | None = None
    description: str | None = None
    location: str | None = None
    participants: list[dict[str, Any]] = Field(default_factory=list)
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    conference_links: list[dict[str, Any]] = Field(default_factory=list)
    provider_extras: dict[str, Any] = Field(default_factory=dict)
    title_state: Literal["available", "private_redacted", "free_busy_only", "policy_hidden"]
    meeting_link_present: bool = False
    attendee_count: int = 0
    roster_state: str = "not_available"
    recipient_candidate_count: int = 0
    privacy_class: str = "unknown"


class UpcomingCalendarEventsResponse(BaseModel):
    events: list[CalendarEventSummary] = Field(default_factory=list)
    truncated: bool = False
    show_upcoming_time: bool = True
    show_upcoming_title: bool = True


class DesktopCalendarPromptEvent(CalendarEventSummary):
    join_prompt_due_at: datetime | None = None
    record_prompt_due_at: datetime | None = None
    join_prompt_state: str
    record_prompt_state: str
    open_meeting_url: str | None = None


class DesktopCalendarPromptResponse(BaseModel):
    notification_owner_id: str | None = None
    notification_workspace_id: str | None = None
    show_upcoming_time: bool = True
    show_upcoming_title: bool = True
    events: list[DesktopCalendarPromptEvent] = Field(default_factory=list)


MeetingDetectionMode = Literal["detect_only", "detect_and_ask"]
MeetingDetectionUploadMode = Literal[
    "local_only",
    "manual_export",
    "workspace_opt_in",
    "dogfood_opt_in",
    "automatic_candidate_upload",
]
MeetingDetectionSupportMode = Literal[
    "prompt_enabled",
    "diagnostic_only",
    "blocked_missing_bundle",
    "manual_or_browser_only",
    "disabled",
]
MeetingDetectionTargetFamily = Literal[
    "native_app",
    "browser_meeting",
    "provider",
    "manual_only",
    "unknown",
]
MeetingDetectionSignalFamily = Literal[
    "macos_audio_hal_assertion",
    "macos_audio_output_assertion",
    "window_metadata",
    "browser_metadata",
    "browser_extension",
    "calendar_overlap",
    "join_intent",
    "system_audio_activity",
    "manual_record_nearby",
    "adapter_health",
]
MeetingDetectionCandidateReason = Literal[
    "stable_mic_duration",
    "repeated_observation",
    "manual_record_nearby",
    "calendar_or_join_hint",
    "vks_name_token",
    "known_vks_vendor",
    "known_registry_neighbor",
    "long_duration_bucket",
]
MeetingDetectionCandidateSuppression = Literal[
    "low_score",
    "short_duration",
    "browser_bundle",
    "audio_utility",
    "system_service",
    "media_player",
    "audio_editor",
    "game",
    "screen_recorder",
    "known_non_target",
    "workspace_upload_disabled",
]


class MeetingTargetBrowserServicePattern(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    service_family: Annotated[SafeClientText, Field(alias="serviceFamily", max_length=80)]
    host_category: Literal["first_party", "enterprise_domain", "unknown"] = Field(
        alias="hostCategory"
    )
    pattern_class: Literal["meeting_room", "join_intent", "landing", "settings", "unsupported"] = (
        Field(
            alias="patternClass",
        )
    )


class MeetingTargetRegistryTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    id: Annotated[
        SafeClientText, Field(min_length=3, max_length=80, pattern=r"^[a-z0-9][a-z0-9_-]{2,80}$")
    ]
    display_name: Annotated[SafeClientText, Field(alias="displayName", min_length=1, max_length=80)]
    market: Literal["global", "russia", "enterprise", "unknown"]
    platform: Literal["macos", "windows", "browser", "cross_platform"]
    target_family: Literal["native_app", "browser_meeting", "provider", "manual_only"] = Field(
        alias="targetFamily",
    )
    mode: MeetingDetectionSupportMode
    evidence: Literal[
        "runtime_verified",
        "runtime_start_verified",
        "package_verified",
        "installed_verified",
        "confirmed",
        "seed",
        "verify_required",
        "future_windows",
    ]
    required_signals: list[
        Literal[
            "macos_audio_hal_assertion",
            "macos_audio_output_assertion",
            "window_metadata",
            "browser_metadata",
            "browser_extension",
            "calendar_or_join_intent",
            "windows_future_adapter",
        ]
    ] = Field(alias="requiredSignals", min_length=1)
    native_bundle_ids: list[
        Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,200}$")]
    ] = Field(
        default_factory=list,
        alias="nativeBundleIds",
    )
    native_bundle_id_prefixes: list[
        Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,200}$")]
    ] = Field(
        default_factory=list,
        alias="nativeBundleIdPrefixes",
    )
    signing_team_ids: list[
        Annotated[str, Field(pattern=r"^[A-Za-z0-9]{4,20}$")]
    ] = Field(
        default_factory=list,
        alias="signingTeamIds",
    )
    windows_process_names: list[
        Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.\- ]{1,200}$")]
    ] = Field(
        default_factory=list,
        alias="windowsProcessNames",
    )
    windows_publishers: list[
        Annotated[SafeClientText, Field(min_length=2, max_length=200)]
    ] = Field(
        default_factory=list,
        alias="windowsPublishers",
    )
    browser_service_patterns: list[MeetingTargetBrowserServicePattern] = Field(
        default_factory=list,
        alias="browserServicePatterns",
    )
    host_domains: list[
        Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9.\-]{1,200}$")]
    ] = Field(
        default_factory=list,
        alias="hostDomains",
    )
    room_path_patterns: list[
        Annotated[str, Field(pattern=r"^/[A-Za-z0-9_./\-#]*$")]
    ] = Field(
        default_factory=list,
        alias="roomPathPatterns",
    )
    exclude_path_patterns: list[
        Annotated[str, Field(pattern=r"^/[A-Za-z0-9_./\-#]*$")]
    ] = Field(
        default_factory=list,
        alias="excludePathPatterns",
    )
    title_cleanup_suffixes: list[
        Annotated[SafeClientText, Field(min_length=2, max_length=120)]
    ] = Field(
        default_factory=list,
        alias="titleCleanupSuffixes",
    )
    supports_custom_domains: bool = Field(default=False, alias="supportsCustomDomains")
    comments: Annotated[SafeClientText, Field(max_length=500)] | None = None


class MeetingTargetNonTargetRule(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    platform: Literal["macos", "windows", "browser"]
    rule_kind: Literal[
        "bundle_id",
        "bundle_prefix",
        "display_name_token",
        "category",
        "windows_process_name",
        "browser_service_family",
    ] = Field(alias="ruleKind")
    rule_value: Annotated[SafeClientText, Field(alias="ruleValue", min_length=2, max_length=240)]
    reason_code: Annotated[SafeClientText, Field(alias="reasonCode", min_length=2, max_length=120)]


class MeetingTargetRegistryDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal[1] = Field(alias="schemaVersion")
    registry_version: Annotated[
        str, Field(alias="registryVersion", pattern=r"^[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]+$")
    ]
    generated_at: datetime = Field(alias="generatedAt")
    expires_at: datetime | None = Field(default=None, alias="expiresAt")
    targets: list[MeetingTargetRegistryTarget] = Field(min_length=1)
    non_target_rules: list[MeetingTargetNonTargetRule] = Field(
        default_factory=list,
        alias="nonTargetRules",
    )


class MeetingDetectionRegistryResponse(MeetingTargetRegistryDocument):
    etag: Annotated[SafeClientText, Field(max_length=160)] | None = None


class MeetingDetectionRollupWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    bucket: Literal["hour", "day"]
    started_at: datetime = Field(alias="startedAt")
    ended_at: datetime = Field(alias="endedAt")


class MeetingDetectionPolicySummary(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    detection_mode: MeetingDetectionMode = Field(alias="detectionMode")
    upload_mode: MeetingDetectionUploadMode = Field(alias="uploadMode")
    unknown_identity_upload_allowed: bool = Field(alias="unknownIdentityUploadAllowed")


class MeetingDetectionDurationBuckets(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    under_5s: int = Field(default=0, alias="under5s", ge=0)
    from_5s_to_30s: int = Field(default=0, alias="from5sTo30s", ge=0)
    from_30s_to_5m: int = Field(default=0, alias="from30sTo5m", ge=0)
    over_5m: int = Field(default=0, alias="over5m", ge=0)


class MeetingDetectionOutcomes(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    observed: int = Field(default=0, ge=0)
    prompt_eligible: int = Field(default=0, alias="promptEligible", ge=0)
    blocked: int = Field(default=0, ge=0)
    prompted: int = Field(default=0, ge=0)
    skipped: int = Field(default=0, ge=0)
    suppressed: int = Field(default=0, ge=0)
    recorded: int = Field(default=0, ge=0)
    ended: int = Field(default=0, ge=0)
    missed_manual_start_nearby: int = Field(default=0, alias="missedManualStartNearby", ge=0)
    health_degraded: int = Field(default=0, alias="healthDegraded", ge=0)


class MeetingDetectionTargetRollup(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    target_id: Annotated[SafeClientText, Field(alias="targetId", min_length=3, max_length=80)]
    target_family: MeetingDetectionTargetFamily = Field(alias="targetFamily")
    support_mode: MeetingDetectionSupportMode = Field(alias="supportMode")
    signal_families: list[MeetingDetectionSignalFamily] = Field(
        default_factory=list, alias="signalFamilies"
    )
    outcomes: MeetingDetectionOutcomes = Field(default_factory=MeetingDetectionOutcomes)
    duration_buckets: MeetingDetectionDurationBuckets = Field(
        default_factory=MeetingDetectionDurationBuckets,
        alias="durationBuckets",
    )
    reason_codes: list[Annotated[SafeClientText, Field(max_length=80)]] = Field(
        default_factory=list,
        alias="reasonCodes",
    )


class MeetingDetectionUnknownNativeAppRollup(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    identity_mode: Literal["redacted", "raw_candidate_allowed"] = Field(alias="identityMode")
    upload_eligibility: Literal[
        "local_only_low_score",
        "local_only_non_target",
        "server_candidate_upload",
    ] = Field(alias="uploadEligibility")
    candidate_score: int = Field(alias="candidateScore", ge=0, le=20)
    candidate_reasons: list[MeetingDetectionCandidateReason] = Field(
        alias="candidateReasons", min_length=1
    )
    stable_observation_count: int = Field(alias="stableObservationCount", ge=0, le=500)
    duration_buckets: MeetingDetectionDurationBuckets = Field(alias="durationBuckets")
    manual_record_nearby_count: int = Field(alias="manualRecordNearbyCount", ge=0, le=50)
    suppression_reasons: list[MeetingDetectionCandidateSuppression] = Field(
        default_factory=list,
        alias="suppressionReasons",
    )
    bundle_id: str | None = Field(
        default=None, alias="bundleId", pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,200}$"
    )
    display_name: SafeClientText | None = Field(
        default=None, alias="displayName", min_length=1, max_length=80
    )
    signing_team_id: str | None = Field(
        default=None, alias="signingTeamId", pattern=r"^[A-Za-z0-9]{5,20}$"
    )
    version: Annotated[SafeClientText, Field(max_length=80)] | None = None
    calendar_or_join_hint_count: int = Field(
        default=0, alias="calendarOrJoinHintCount", ge=0, le=50
    )
    non_target_suppression_count: int = Field(
        default=0, alias="nonTargetSuppressionCount", ge=0, le=500
    )
    user_remembered_count: int = Field(default=0, alias="userRememberedCount", ge=0, le=1)


class MeetingDetectionUnknownBrowserDomainRollup(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    identity_mode: Literal["redacted", "raw_candidate_allowed"] = Field(alias="identityMode")
    upload_eligibility: Literal[
        "local_only_low_score",
        "local_only_non_target",
        "server_candidate_upload",
    ] = Field(alias="uploadEligibility")
    candidate_score: int = Field(alias="candidateScore", ge=0, le=20)
    candidate_reasons: list[MeetingDetectionCandidateReason] = Field(
        alias="candidateReasons", min_length=1
    )
    stable_observation_count: int = Field(alias="stableObservationCount", ge=0, le=500)
    manual_record_nearby_count: int = Field(
        default=0, alias="manualRecordNearbyCount", ge=0, le=50
    )
    calendar_or_join_hint_count: int = Field(
        default=0, alias="calendarOrJoinHintCount", ge=0, le=50
    )
    user_remembered_count: int = Field(default=0, alias="userRememberedCount", ge=0, le=1)
    suppression_reasons: list[MeetingDetectionCandidateSuppression] = Field(
        default_factory=list,
        alias="suppressionReasons",
    )
    domain: str | None = Field(
        default=None,
        min_length=3,
        max_length=200,
        pattern=r"^[a-z0-9][a-z0-9.\-]{1,198}[a-z0-9]$",
    )


class MeetingDetectionUnknownWindowsPublisherRollup(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    identity_mode: Literal["redacted", "raw_candidate_allowed"] = Field(alias="identityMode")
    upload_eligibility: Literal[
        "local_only_low_score",
        "local_only_non_target",
        "server_candidate_upload",
    ] = Field(alias="uploadEligibility")
    candidate_score: int = Field(alias="candidateScore", ge=0, le=20)
    candidate_reasons: list[MeetingDetectionCandidateReason] = Field(
        alias="candidateReasons", min_length=1
    )
    stable_observation_count: int = Field(alias="stableObservationCount", ge=0, le=500)
    manual_record_nearby_count: int = Field(
        default=0, alias="manualRecordNearbyCount", ge=0, le=50
    )
    calendar_or_join_hint_count: int = Field(
        default=0, alias="calendarOrJoinHintCount", ge=0, le=50
    )
    user_remembered_count: int = Field(default=0, alias="userRememberedCount", ge=0, le=1)
    suppression_reasons: list[MeetingDetectionCandidateSuppression] = Field(
        default_factory=list,
        alias="suppressionReasons",
    )
    executable_name: str | None = Field(
        default=None,
        alias="executableName",
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_. \-]{0,115}\.[eE][xX][eE]$",
    )
    publisher_subject: SafeClientText | None = Field(
        default=None,
        alias="publisherSubject",
        min_length=2,
        max_length=160,
    )
    publisher_cert_sha256: str | None = Field(
        default=None,
        alias="publisherCertSha256",
        pattern=r"^[0-9a-f]{64}$",
    )
    display_name: SafeClientText | None = Field(
        default=None,
        alias="displayName",
        min_length=1,
        max_length=80,
    )


class MeetingDetectionResourceRollup(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    cpu_p95_percent_bucket: Literal[
        "not_measured", "under_1", "from_1_to_2", "from_2_to_5", "over_5"
    ] = Field(
        default="not_measured",
        alias="cpuP95PercentBucket",
    )
    memory_overhead_bucket_mb: Literal[
        "not_measured", "under_10", "from_10_to_30", "from_30_to_60", "over_60"
    ] = Field(
        default="not_measured",
        alias="memoryOverheadBucketMb",
    )
    parser_restart_count: int = Field(alias="parserRestartCount", ge=0)
    dropped_event_count: int = Field(alias="droppedEventCount", ge=0)
    disk_bytes_written: int = Field(alias="diskBytesWritten", ge=0)
    upload_attempt_count: int = Field(alias="uploadAttemptCount", ge=0)


class MeetingDetectionTelemetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal[1] = Field(alias="schemaVersion")
    client_version: Annotated[
        SafeClientText, Field(alias="clientVersion", min_length=1, max_length=80)
    ]
    platform: Literal["macos", "windows"]
    os_version_major: Annotated[
        SafeClientText, Field(alias="osVersionMajor", min_length=1, max_length=40)
    ]
    registry_version: Annotated[
        SafeClientText, Field(alias="registryVersion", min_length=1, max_length=80)
    ]
    candidate_filter_version: Annotated[
        SafeClientText, Field(alias="candidateFilterVersion", min_length=1, max_length=80)
    ]
    created_at: datetime = Field(alias="createdAt")
    rollup_window: MeetingDetectionRollupWindow = Field(alias="rollupWindow")
    policy: MeetingDetectionPolicySummary
    target_rollups: list[MeetingDetectionTargetRollup] = Field(
        default_factory=list, alias="targetRollups", max_length=200
    )
    unknown_native_app_rollups: list[MeetingDetectionUnknownNativeAppRollup] = Field(
        default_factory=list,
        alias="unknownNativeAppRollups",
        max_length=100,
    )
    unknown_browser_domain_rollups: list[MeetingDetectionUnknownBrowserDomainRollup] = Field(
        default_factory=list,
        alias="unknownBrowserDomainRollups",
        max_length=100,
    )
    unknown_windows_publisher_rollups: list[MeetingDetectionUnknownWindowsPublisherRollup] = Field(
        default_factory=list,
        alias="unknownWindowsPublisherRollups",
        max_length=100,
    )
    resource_rollup: MeetingDetectionResourceRollup = Field(alias="resourceRollup")


class MeetingDetectionTelemetryResponse(BaseModel):
    batch_id: UUID
    dedupe_status: Literal["created", "duplicate"]
    accepted_target_rollup_count: int = Field(ge=0)
    accepted_candidate_count: int = Field(ge=0)
    suppressed_candidate_count: int = Field(ge=0)
    registry_version: SafeClientText
    next_upload_after: datetime


class ResolveRecordingCalendarContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recording_started_at: datetime
    decision_intent: CalendarMatchDecisionIntent
    event_id: UUID | None = None
    detected_provider_family: Annotated[
        SafeClientText,
        Field(min_length=2, max_length=80, pattern=r"^[a-z0-9][a-z0-9_-]{1,79}$"),
    ] | None = None
    contract_version: Literal["calendar_auto_context_v1"]

    @field_validator("recording_started_at")
    @classmethod
    def require_timezone_aware_start(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("recording_started_at must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_event_selection(self) -> "ResolveRecordingCalendarContextRequest":
        if self.decision_intent is CalendarMatchDecisionIntent.USER_SELECTED:
            if self.event_id is None:
                raise ValueError("event_id is required for user_selected intent")
        elif self.event_id is not None:
            raise ValueError("event_id is allowed only for user_selected intent")
        return self


class ResolveRecordingCalendarContextResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt_id: UUID
    context_state: CalendarMatchAttemptState
    reason_code: CalendarContextReasonCode
    context_confidence: CalendarContextConfidence
    candidate_count: int = Field(ge=0)
    matcher_version: Annotated[SafeClientText, Field(min_length=1, max_length=80)]
    expires_at: datetime


class CalendarContextCandidateView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    safe_title: Annotated[SafeClientText, Field(max_length=500)] | None = None
    starts_at: datetime
    ends_at: datetime
    safe_source_label: Annotated[SafeClientText, Field(min_length=1, max_length=160)]
    roster_state: CalendarContextRosterState = CalendarContextRosterState.NOT_AVAILABLE
    participant_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_event_interval(self) -> "CalendarContextCandidateView":
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at")
        return self


class CalendarRosterSnapshotItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participant_kind: Annotated[SafeClientText, Field(min_length=1, max_length=80)]
    response_status: Annotated[SafeClientText, Field(min_length=1, max_length=80)]
    display_name: Annotated[SafeClientText, Field(max_length=240)] | None = None
    email_present: bool = False
    workspace_relation: Annotated[SafeClientText, Field(min_length=1, max_length=80)] = "unknown"
    recipient_candidate_class: Annotated[SafeClientText, Field(min_length=1, max_length=80)] = (
        "unknown"
    )


class CalendarContextRosterView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roster_state: CalendarContextRosterState = CalendarContextRosterState.NOT_AVAILABLE
    participant_count: int = Field(default=0, ge=0)
    participants: list[CalendarRosterSnapshotItem] = Field(default_factory=list, max_length=100)


class PreviousRecurringMeetingView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meeting_id: UUID
    safe_title: Annotated[SafeClientText, Field(max_length=500)] | None = None
    started_at: datetime
    readiness_state: PreviousRecurringMeetingReadiness


class MeetingCalendarContextSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: CalendarContextState
    label: Annotated[SafeClientText, Field(min_length=1, max_length=160)]
    reason_label: Annotated[
        SafeClientText | None,
        Field(
            default=None,
            min_length=1,
            max_length=240,
            exclude_if=lambda value: value is None,
        ),
    ]
    title_source: MeetingTitleSource | None = None
    needs_owner_action: bool = False


class PutMeetingCalendarContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    context_reason: Literal[
        "manual_selection",
        "ambiguity_resolution",
        "correction",
        "current_event_prompt",
        "event_start_prompt",
    ]


class MeetingCalendarContextResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meeting_id: UUID
    event_id: UUID | None = None
    context_state: CalendarContextState
    context_confidence: CalendarContextConfidence | None = None
    reason_code: CalendarContextReasonCode | None = None
    decision_source: CalendarContextDecisionSource | None = None
    title_source: MeetingTitleSource | LegacyMeetingTitleSource | None = None
    matched_title: Annotated[SafeClientText, Field(max_length=500)] | None = None
    matched_event_starts_at: datetime | None = None
    matched_event_ends_at: datetime | None = None
    candidate_count: int = Field(default=0, ge=0)
    candidates: list[CalendarContextCandidateView] = Field(default_factory=list, max_length=10)
    roster: CalendarContextRosterView | None = None
    previous_recurring_meeting: PreviousRecurringMeetingView | None = None
    can_change: bool = False
    can_clear: bool = False


class TrackDescriptor(BaseModel):
    track_role: TrackRole
    codec: str
    sample_rate_hz: int = Field(gt=0)
    channel_count: int = Field(gt=0)
    duration_seconds: int = Field(gt=0)
    byte_length: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class MediaRevisionSummary(BaseModel):
    media_revision_id: UUID | None = None
    local_media_revision_id: str | None = None
    revision_number: int = 1
    source_kind: MediaRevisionSourceKind = MediaRevisionSourceKind.INITIAL_RECORDING
    status: MediaRevisionStatus = MediaRevisionStatus.PENDING_UPLOAD
    manifest_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    track_sha256_by_role: dict[str, str] = Field(default_factory=dict)


class CreateMeetingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    local_recording_id: Annotated[SafeClientText, Field(min_length=1, max_length=240)]
    local_media_revision_id: (
        Annotated[SafeClientText, Field(min_length=1, max_length=300)] | None
    ) = None
    source_kind: Literal[MediaRevisionSourceKind.INITIAL_MIXED_RECORDING] = (
        MediaRevisionSourceKind.INITIAL_MIXED_RECORDING
    )
    media_scribe_source_mode: Literal["single_wav_v1"] = "single_wav_v1"
    title: Annotated[SafeClientText, Field(max_length=500)] | None = None
    title_source: DesktopMeetingTitleSource | None = None
    file_stem: Annotated[SafeClientText, Field(min_length=1, max_length=200)] | None = None
    calendar_match_attempt_id: UUID | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    recording_display_timezone_offset_minutes: int | None = Field(
        default=None, ge=-14 * 60, le=14 * 60
    )
    duration_seconds: int = Field(gt=0)
    language: Annotated[SafeClientText, Field(max_length=64)] | None = None

    @field_validator("language")
    @classmethod
    def validate_transcription_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_transcription_language(value)


class StrictCalendarMeetingRequest(CreateMeetingRequest):
    calendar_match_attempt_id: UUID
    started_at: AwareDatetime


class MeetingResponse(BaseModel):
    meeting_id: UUID
    workspace_id: UUID
    local_recording_id: str
    local_media_revision_id: str | None = None
    title: str | None = None
    title_source: MeetingTitleSource | LegacyMeetingTitleSource = MeetingTitleSource.GENERIC
    media_revision: MediaRevisionSummary | None = None
    status: MeetingStatus
    processing_status: ProcessingStatus
    started_at: datetime | None = None
    ended_at: datetime | None = None
    recording_display_timezone_offset_minutes: int | None = None
    calendar_context: MeetingCalendarContextSummary | None = None
    created_at: datetime | None = None


class CreateUploadSessionRequest(BaseModel):
    expected_tracks: list[TrackRole] = Field(
        default_factory=lambda: [TrackRole.MANIFEST, TrackRole.MEDIA, TrackRole.PLAYBACK]
    )
    expected_track_sizes: dict[TrackRole, int] = Field(default_factory=dict)
    manifest_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class CreateCalendarUploadSessionRequest(CreateUploadSessionRequest):
    model_config = ConfigDict(extra="forbid")

    expected_media_revision_id: UUID
    calendar_match_attempt_id: UUID


class CreateMediaRevisionUploadSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    local_media_revision_id: Annotated[SafeClientText, Field(min_length=1, max_length=300)]
    source_kind: MediaRevisionSourceKind = MediaRevisionSourceKind.REPROCESS
    duration_seconds: int = Field(gt=0)
    expected_tracks: list[TrackRole] = Field(default_factory=list)
    expected_track_sizes: dict[TrackRole, int] = Field(default_factory=dict)


class UploadSessionResponse(BaseModel):
    session_id: UUID
    meeting_id: UUID
    media_revision_id: UUID | None = None
    status: UploadSessionStatus
    upload_strategy: UploadStrategy = UploadStrategy.SERVER_MEDIATED
    expires_at: datetime
    expected_tracks: list[TrackRole] = Field(default_factory=list)
    expected_track_sizes: dict[TrackRole, int] = Field(default_factory=dict)
    accepted_bytes_by_track: dict[str, int] = Field(default_factory=dict)
    processing_status: ProcessingStatus = ProcessingStatus.NOT_SUBMITTED
    archive_audio: bool = True
    workflow_id: None = None
    mediascribe_job_id: None = None
    desktop_label: str | None = None
    desktop_truth_rule: str | None = None


class CalendarUploadSessionProof(BaseModel):
    session_id: UUID
    meeting_id: UUID
    media_revision_id: UUID
    status: Literal["pending", "uploading"]
    expires_at: datetime
    expected_tracks: list[TrackRole]
    expected_track_sizes: dict[TrackRole, int]


class MediaRevisionUploadSessionResponse(BaseModel):
    """Durable reprocess upload handle pinned to one immutable revision."""

    media_revision: MediaRevisionSummary
    upload_session: UploadSessionResponse


PlaybackPreparationStateValue = Literal[
    "preparing",
    "available",
    "unavailable",
    "deleting",
    "deleted",
]
PlaybackPreparationReasonCode = Literal[
    "normalization_queued",
    "normalization_running",
    "normalization_publishing",
    "normalization_retry_wait",
    "reconciliation_pending",
    "canonical_artifact_missing",
    "canonical_ready",
    "access_denied",
    "audio_not_archived",
    "storage_capacity_exceeded",
    "empty_source",
    "no_audio",
    "ambiguous_audio_tracks",
    "unsupported_media",
    "encrypted_media",
    "corrupt_source",
    "limit_exceeded",
    "source_missing",
    "source_mismatch",
    "meeting_deleting",
    "meeting_deleted",
    "audio_purged",
]
RetentionPolicyStateValue = Literal[
    "active",
    "blocked",
    "unsafe",
    "expired",
    "not_configured",
]
StorageThresholdValue = Literal["normal", "80%", "95%", "full", "unknown"]
StorageActionValue = Literal["none", "open_billing_storage", "contact_owner"]


class DesktopPlaybackProof(BaseModel):
    """Per-response playback proof; every default stays fail-closed."""

    state: PlaybackPreparationStateValue = "unavailable"
    can_play: bool = False
    reason_code: PlaybackPreparationReasonCode = "no_audio"
    media_revision_id: UUID | None = None
    local_media_revision_id: str | None = None
    object_verified: bool = False
    verified_at: datetime | None = None
    automatic_recovery: bool = False


class DesktopSyncRetentionState(BaseModel):
    delete_after: datetime | None = None
    policy_state: RetentionPolicyStateValue = "not_configured"


class DesktopSyncFinalizedUploadState(BaseModel):
    session_id: UUID
    media_revision_id: UUID
    local_media_revision_id: str | None = None
    archive_audio: bool
    finalized_at: datetime | None = None
    status: UploadSessionStatus = UploadSessionStatus.FINALIZED


class DesktopStorageStatusResponse(BaseModel):
    billing_role: Literal["owner", "admin", "member"]
    access_mode: Literal["manage", "read_only"]
    plan_code: str
    used_bytes: int | None = None
    reserved_bytes: int | None = None
    capacity_bytes: int | None = None
    available_bytes: int | None = None
    threshold: StorageThresholdValue = "unknown"
    action: StorageActionValue = "none"
    action_path: str | None = None
    meeting_retention_days: int | None = None
    source_audio_retention_days: int | None = None
    retention_policy_state: RetentionPolicyStateValue = "not_configured"
    observed_at: datetime | None = None


class DesktopSyncMeetingState(BaseModel):
    meeting_id: UUID
    status: MeetingStatus
    processing_status: ProcessingStatus
    deletion_state: DeletionState = DeletionState.NONE
    access_state: str = "owner"
    retention: DesktopSyncRetentionState = Field(default_factory=DesktopSyncRetentionState)


class MissingRange(BaseModel):
    start: int = Field(ge=0)
    end: int = Field(ge=0)


class DesktopSyncUploadSessionState(BaseModel):
    session_id: UUID | None = None
    status: UploadSessionStatus | None = None
    expected_tracks: list[TrackRole] = Field(default_factory=list)
    accepted_bytes_by_track: dict[str, int] = Field(default_factory=dict)
    missing_ranges_by_track: dict[str, list[MissingRange]] = Field(default_factory=dict)
    desktop_truth_rule: str = "server_ranges_authoritative"


class DesktopSyncProcessingState(BaseModel):
    status: ProcessingStatus = ProcessingStatus.NOT_SUBMITTED
    workflow_id: str | None = None
    reason_code: str | None = None


class DesktopSyncReviewState(BaseModel):
    available: bool = False
    status: str = "unavailable"
    media_revision_id: UUID | None = None
    transcript_available: bool = False
    diarization_available: bool = False
    content_available: bool = False
    summary_status: str | None = None
    web_url: str | None = None
    desktop_url: str | None = None


class DesktopSyncConflict(BaseModel):
    state: SyncConflictState = SyncConflictState.NONE
    reason: str | None = None
    next_action: str = "continue_upload"


class CustodyIncidentReadModel(BaseModel):
    safe_recording_identity: Annotated[SafeClientText, Field(max_length=180)]
    reason_category: Annotated[SafeClientText, Field(max_length=120)]
    problem_code: Annotated[SafeClientText, Field(max_length=120)]
    owner: CustodyOwner
    retry_class: CustodyRetryClass
    normal_user_action: CustodyNormalUserAction
    created_at: datetime | None = None
    updated_at: datetime | None = None
    lifecycle_state: CustodyState
    retention_deadline: datetime | None = None
    server_identity_present: bool
    metadata_safety: CustodyMetadataSafety = CustodyMetadataSafety.METADATA_ONLY


class CustodyReadModel(BaseModel):
    state: CustodyState
    upload_state: CustodyUploadState
    processing_state: CustodyProcessingState
    owner: CustodyOwner
    retry_class: CustodyRetryClass
    normal_user_action: CustodyNormalUserAction
    display_priority: int = Field(ge=0)
    review_available: bool = False
    review_desktop_url: str | None = None
    safe_incident_available: bool = False
    incident: CustodyIncidentReadModel | None = None
    retention_deadline: datetime | None = None
    copy_key: Annotated[str, Field(pattern=r"^custody\.[a-z0-9_]+$")]
    metadata_safety: CustodyMetadataSafety = CustodyMetadataSafety.METADATA_ONLY


class DesktopCalendarMatchReceipt(BaseModel):
    attempt_id: UUID
    state: Literal["matched_user", "declined_by_user"]


class DesktopRecordingSyncStateResponse(BaseModel):
    local_recording_id: str
    local_media_revision_id: str
    meeting: DesktopSyncMeetingState
    media_revision: MediaRevisionSummary
    upload_session: DesktopSyncUploadSessionState
    processing: DesktopSyncProcessingState
    review: DesktopSyncReviewState
    playback: DesktopPlaybackProof = Field(default_factory=DesktopPlaybackProof)
    finalized_upload: DesktopSyncFinalizedUploadState | None = None
    conflict: DesktopSyncConflict = Field(default_factory=DesktopSyncConflict)
    custody: CustodyReadModel | None = None
    calendar_match_receipt: DesktopCalendarMatchReceipt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class UploadPartResponse(BaseModel):
    session_id: UUID
    track_role: TrackRole
    part_number: int = Field(ge=0)
    byte_offset: int = Field(ge=0)
    byte_length: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: str = "accepted"


class MissingRangesResponse(BaseModel):
    session_id: UUID
    missing_ranges_by_track: dict[TrackRole, list[MissingRange]]


class FinalizeUploadRequest(BaseModel):
    manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    tracks: list[TrackDescriptor] = Field(min_length=2)
    archive_audio: bool = True


class FinalizeUploadResponse(BaseModel):
    meeting: MeetingResponse
    upload_session: UploadSessionResponse
    object_count: int = Field(ge=0)
    workflow_started: bool = False
    mediascribe_job_created: bool = False


class ManualMediaUploadResponse(FinalizeUploadResponse):
    request_mode: Literal["single_track"] = "single_track"


class AbortUploadRequest(BaseModel):
    reason: Annotated[SafeClientText, Field(max_length=240)] | None = None


class ProcessingPickupRequest(BaseModel):
    meeting_id: UUID | None = None
    limit: int = Field(default=25, ge=1, le=100)
    archive_audio: bool | None = None


class ProcessingPickupResponse(BaseModel):
    accepted: bool
    started_count: int = Field(ge=0)
    reused_count: int = Field(ge=0)
    blocked_count: int = Field(ge=0)
    meeting_ids: list[UUID] = Field(default_factory=list)


class ProcessingArtifactProjection(BaseModel):
    state: str = "not_requested"
    visible: bool = False


class ProcessingStatusResponse(BaseModel):
    meeting_id: UUID
    media_revision_id: UUID | None = None
    workspace_id: UUID
    state: ProcessingStatus
    archive_audio: bool = True
    transient_state: str = "not_applicable"
    transient_purge_due_at: datetime | None = None
    reason_code: str | None = None
    workflow_id: str | None = None
    attempt_ordinal: int = Field(default=1, ge=1)
    mediascribe_job_id_present: bool = False
    content_available: bool = False
    transcript_available: bool = False
    diarization_available: bool = False
    summary_status: str = "not_requested"
    retry_class: Literal["none", "retryable", "unknown_outcome", "terminal"] = "none"
    next_attempt_at: datetime | None = None
    next_attempt_source: (
        Literal[
            "provider_retry_after", "provider_next_retry_at", "server_fallback", "manual_override"
        ]
        | None
    ) = None
    schedule_generation: int = Field(default=0, ge=0)
    server_time: datetime | None = None
    manual_action: Literal[
        "none",
        "check_now",
        "retry_preparation",
        "new_attempt",
        "upload_another",
        "contact_support",
    ] = "none"
    attempt_in_flight: bool = False
    artifacts: dict[str, ProcessingArtifactProjection] = Field(default_factory=dict)
    updated_at: datetime | None = None


class ProcessingCheckRequest(BaseModel):
    """Optional client fence for a same-job manual processing check.

    The value is never echoed or persisted as supplied.  The API derives a
    bounded command identifier from it before sending anything to Temporal.
    """

    model_config = ConfigDict(extra="forbid")

    command_id: SafeClientText | None = Field(default=None, max_length=240)
    schedule_generation: int | None = Field(default=None, ge=0)
    media_revision_id: UUID | None = None
    attempt_ordinal: int | None = Field(default=None, ge=1)


class ProcessingCheckResponse(ProcessingStatusResponse):
    """Content-safe projection plus the result of the manual command claim."""

    request_result: Literal[
        "accepted",
        "already_in_flight",
        "stale_schedule",
        "duplicate_suppressed",
        "not_safe",
    ] = "accepted"
    command_id: Annotated[
        str,
        StringConstraints(pattern=r"^processing-check-[0-9a-f]{32}$"),
    ]
    same_job_check: bool = False
    dispatch: Literal["update", "signal"] | None = None


class ProcessingAttemptResponse(ProcessingStatusResponse):
    """Result of an explicitly authorized new business attempt admission."""

    attempt_result: Literal["created", "already_in_flight"]
    dispatch: Literal["started", "reused"] | None = None


class ProcessingReprocessRequest(BaseModel):
    """Optimistic fence for one owner-confirmed replacement attempt."""

    model_config = ConfigDict(extra="forbid")

    expected_workflow_id: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            max_length=80,
            pattern=r"^processing/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?:/[1-9][0-9]*)?$",
        ),
    ]
    expected_media_revision_id: UUID
    language: Annotated[SafeClientText, Field(max_length=64)] | None = None

    @field_validator("language")
    @classmethod
    def validate_reprocess_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_transcription_language(value)


class ProcessingReprocessResponse(ProcessingStatusResponse):
    """Result of predecessor/successor admission for a ready recording."""

    request_result: Literal["created", "replayed", "already_in_flight"]
    dispatch: Literal["started", "reused"] | None = None


class CreateDeletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_boundary: Literal["Delete this meeting everywhere GRAF controls."]
    reason_code: DeletionReasonCode = DeletionReasonCode.USER_REQUEST


class DeletionLifecycleState(BaseModel):
    state: DeletionState
    label: str
    reason: str | None = None
    can_retry: bool
    can_view_report: bool


class ArtifactDeletionState(BaseModel):
    artifact_class: str
    control_scope: DeletionControlScope
    state: DeletionArtifactState
    label: str
    safe_reason: str | None = None
    completed_at: datetime | None = None


class LocalPurgeTask(BaseModel):
    task_id: UUID
    meeting_id: UUID
    task_type: LocalPurgeTaskType
    state: LocalPurgeTaskState
    safe_reason: str | None = None
    expires_at: datetime
    ack_url: str | None = None


class LocalPurgeTaskList(BaseModel):
    tasks: list[LocalPurgeTask] = Field(default_factory=list)


class LocalPurgeAckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal[
        LocalPurgeTaskState.ACKNOWLEDGED,
        LocalPurgeTaskState.FAILED,
        LocalPurgeTaskState.LOCAL_EXPIRY_RELIED_UPON,
    ]
    reason_code: Annotated[SafeClientText, Field(max_length=120)] | None = None
    client_version: Annotated[SafeClientText, Field(max_length=80)] | None = None
    completed_at: datetime | None = None


LifecycleActivityOutcome = Literal[
    "accepted", "denied", "completed", "failed", "skipped", "blocked"
]


class LifecycleActivityItem(BaseModel):
    event_id: UUID
    event_type: Annotated[SafeClientText, Field(max_length=120)]
    actor_label: Annotated[SafeClientText, Field(max_length=80)]
    outcome: LifecycleActivityOutcome
    safe_reason: Annotated[SafeClientText, Field(max_length=240)] | None = None
    created_at: datetime


class DeletionVerificationReport(BaseModel):
    meeting_id: UUID
    request_id: UUID
    overall_state: DeletionState
    bounded_copy: str
    artifact_states: list[ArtifactDeletionState] = Field(default_factory=list)
    backup: ArtifactDeletionState
    local_purge: list[LocalPurgeTask] = Field(default_factory=list)
    dependencies: list[ArtifactDeletionState] = Field(default_factory=list)
    post_egress_limits: list[ArtifactDeletionState] = Field(default_factory=list)
    activity: list[LifecycleActivityItem] = Field(default_factory=list)
    generated_at: datetime | None = None


class DeletionRequestResponse(BaseModel):
    receipt_type: Literal["meeting_deletion"] = "meeting_deletion"
    phase: Literal["accepted"] = "accepted"
    deletion_epoch: int = Field(ge=0)
    local_recording_id: str | None = None
    request_id: UUID
    meeting_id: UUID
    lifecycle: DeletionLifecycleState
    report_url: str


class RetentionRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=100, ge=1, le=500)
    dry_run: bool = True


class RetentionRunResponse(BaseModel):
    evaluated: int = Field(ge=0)
    created_requests: int = Field(ge=0)
    skipped: int = Field(ge=0)
    blocked: int = Field(ge=0)
    policy_snapshot_id: UUID | None = None


MeetingReviewStatus = Literal[
    "local_only",
    "uploading",
    "submitted",
    "processing",
    "ready",
    "partial",
    "blocked",
    "failed",
    "unavailable",
    "deleted_future",
]
MeetingSource = Literal["desktop_recording", "video_recording", "manual_upload", "unknown"]
PrimaryAction = Literal["open", "wait", "retry_future", "open_status", "unavailable"]
SourceRoleView = Literal[
    "local_microphone",
    "incoming_system",
    "uploaded_media",
    "canonical_mixed",
    "unknown",
]
PlaybackUnavailableReason = Literal[
    "none",
    "no_audio",
    "policy_disabled",
    "access_denied",
    "processing",
    "failed",
    "deleted",
    "deleting",
    "audio_purged",
    "transcript_only",
    "review_audio_unavailable",
    "storage_unavailable",
]
PlaybackSourceMode = Literal["none", "stored_review_m4a"]
GovernanceState = Literal[
    "available", "disabled", "planned", "policy_blocked", "browser_handoff", "out_of_scope"
]
SlotStateValue = Literal["available", "disabled", "planned", "policy_blocked", "out_of_scope"]
NextAction = Literal["wait", "retry_future", "contact_operator", "open_desktop_queue", "none"]
AccessState = Literal["owner", "team", "shared", "denied", "unavailable", "deleted"]
ArtifactClass = Literal["audio", "transcript", "summary", "package"]
ArtifactEgressStateValue = Literal[
    "available",
    "policy_blocked",
    "missing",
    "processing",
    "failed",
    "deleted",
    "owner_only",
    "audit_unavailable",
]
ArtifactAction = Literal["download", "export", "disabled"]
ContentExportScope = Literal["transcript", "summary", "combined"]
ContentExportFormat = Literal["txt", "md", "csv", "xlsx", "json", "srt", "vtt"]
CONTENT_EXPORT_FORMATS_BY_SCOPE: dict[ContentExportScope, tuple[ContentExportFormat, ...]] = {
    "transcript": ("txt", "md", "csv", "xlsx", "json", "srt", "vtt"),
    "summary": ("txt", "md", "xlsx", "json"),
    "combined": ("txt", "md", "xlsx", "json"),
}
CONTENT_EXPORT_FORMATS = frozenset(
    format_name for formats in CONTENT_EXPORT_FORMATS_BY_SCOPE.values() for format_name in formats
)
ContentExportReadinessState = Literal[
    "available",
    "processing",
    "partial",
    "missing",
    "denied",
    "deletion_in_progress",
    "failed",
    "audit_unavailable",
]
TeamVisibilityState = Literal["enabled", "disabled", "policy_blocked"]
CopyLinkState = Literal["available", "auth_required", "disabled"]
PublicLinkState = Literal["disabled_by_default", "policy_blocked"]
ShareGrantStatus = Literal["active", "revoked"]
ActivityOutcome = Literal["allowed", "denied", "completed", "failed", "prepared"]
ExportPackageStatus = Literal["requested", "ready", "failed", "expired"]
SummaryTemplateKind = Literal["builtin", "personal"]
SummaryTemplateStatus = Literal["active", "archived", "deleted"]
SummaryDetailLevel = Literal["brief", "standard", "detailed"]
SummaryOutputLanguage = Literal["auto", "ru", "en"]
SummaryTypeCatalogGroup = Literal["personal", "built_in", "additional"]
SummaryTypeCategory = Literal[
    "personal",
    "general",
    "team_project",
    "people_learning",
    "customer_revenue",
    "high_stakes",
]
SummaryTypeAvailabilityState = Literal["available", "unavailable", "retired"]
SummaryTypeResultState = Literal["ready", "absent"]
SummaryTypeGenerationState = Literal[
    "idle",
    "preparing",
    "updating",
    "blocked",
    "deferred",
    "error",
    "ambiguous",
    "no_supported_content",
]
SummaryTypeSourceState = Literal[
    "not_ready",
    "transcript_failed",
    "empty",
    "current",
    "stale",
]
SummaryTypeNextAction = Literal[
    "wait",
    "retry_safe",
    "switch_type",
    "open_transcript",
    "correct_transcript_language",
]
SummaryTypeProvenanceSource = Literal["observed_reference", "graf_extension", "user_owned"]
SummaryTypeRightsState = Literal[
    "not_applicable",
    "cleared",
    "replacement_required",
    "blocked",
]
SummaryTypeDeviationCode = Literal[
    "accessibility",
    "localization",
    "privacy",
    "security",
    "deletion_truth",
    "reference_defect",
    "rights",
    "graf_extension",
]
SummarySection = Literal[
    "summary",
    "key_points",
    "decisions",
    "action_items",
    "followups",
    "risks",
    "questions",
    "evidence",
]
SummaryCandidateState = Literal[
    "queued",
    "generating",
    "blocked_dependency",
    "candidate",
    "accepted",
    "rejected",
    "failed",
    "cancelled",
]
SummaryCandidateProjectionState = Literal[
    "generating",
    "ready",
    "accepted",
    "closed",
    "failed",
    "blocked",
    "stale",
    "expired",
]
SummaryCandidateReasonCode = Literal[
    "generating",
    "dismissed",
    "cancelled",
    "result_invalid",
    "transcript_unavailable",
    "source_unavailable",
    "source_changed",
    "template_unavailable",
    "revision_changed",
    "prompt_invalid",
    "provider_outcome_unknown",
    "content_unavailable",
    "input_too_large",
    "generation_in_progress",
    "meeting_deleting",
    "meeting_deleted",
    "temporary_unavailable",
    "prompt_unavailable",
    "provider_unavailable",
    "generation_failed",
]
SummaryCandidateNextAction = Literal[
    "wait",
    "review",
    "new_candidate",
    "refresh",
    "choose_format",
    "refresh_status",
    "open_meeting",
    "open_meetings",
    "retry",
]
ShareAudienceType = Literal["user", "workspace", "team", "link"]
ShareContentScope = Literal["summary_only", "full_meeting"]
ShareCapabilityState = Literal["available", "policy_blocked", "auth_required"]
ShareRecipientSource = Literal["workspace", "calendar", "workspace_calendar"]
ShareRecipientType = Literal["workspace_member"]
ShareRecipientFreshness = Literal["current", "stale", "unknown"]
ExternalInvitationState = Literal["available", "disabled"]
ShareInvitationStatus = Literal[
    "pending",
    "sending",
    "sent",
    "accepted",
    "expired",
    "revoked",
    "failed",
    "outcome_unknown",
    "deleted",
]


class CreateSummaryTemplateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: SafeClientText = Field(min_length=1, max_length=80)
    purpose: SafeClientText = Field(min_length=1, max_length=240)
    sections: list[SummarySection] = Field(min_length=1, max_length=8)
    output_language: SummaryOutputLanguage
    detail_level: SummaryDetailLevel

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("sections")
    @classmethod
    def require_unique_sections(cls, value: list[SummarySection]) -> list[SummarySection]:
        if len(value) != len(set(value)):
            raise ValueError("summary sections must be unique")
        return value


class UpdateSummaryTemplateRequest(CreateSummaryTemplateRequest):
    expected_version: int = Field(ge=1)


class SummaryTemplateView(BaseModel):
    actor: str = ""
    workspace: str = ""
    template_id: UUID | None = None
    template_key: str
    kind: SummaryTemplateKind
    name: str
    purpose: str
    sections: list[SummarySection]
    output_language: SummaryOutputLanguage
    detail_level: SummaryDetailLevel
    version: int = Field(ge=1)
    status: SummaryTemplateStatus
    can_edit: bool = False
    can_duplicate: bool = True


class SummaryTemplateListResponse(BaseModel):
    actor: str = ""
    workspace: str = ""
    default_template_key: str
    can_manage_default: bool = False
    recommended: list[SummaryTemplateView] = Field(default_factory=list, max_length=4)
    personal: list[SummaryTemplateView] = Field(default_factory=list, max_length=100)


class SummaryTypeProvenanceV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: SummaryTypeProvenanceSource
    evidence_id: str | None = Field(default=None, min_length=1, max_length=128)
    rights_state: SummaryTypeRightsState


class SummaryTypeCatalogEntryV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    catalog_version: str = Field(min_length=1, max_length=64)
    template_key: str = Field(min_length=1, max_length=120)
    template_version: int = Field(ge=1)
    resolved_locale: str = Field(min_length=1, max_length=35)
    localized_name: str = Field(min_length=1, max_length=120)
    localized_description: str = Field(min_length=1, max_length=240)
    catalog_group: SummaryTypeCatalogGroup
    group_rank: int = Field(ge=0, le=65535)
    category: SummaryTypeCategory
    quick_rank: int | None = Field(default=None, ge=0, le=65535)
    full_rank: int = Field(ge=0, le=65535)
    availability_state: SummaryTypeAvailabilityState
    provenance: SummaryTypeProvenanceV1
    deviation_codes: list[SummaryTypeDeviationCode] = Field(default_factory=list, max_length=8)
    result_state: SummaryTypeResultState
    generation_state: SummaryTypeGenerationState
    source_state: SummaryTypeSourceState
    current_outcome_set_id: UUID | None = None
    attempt_id: UUID | None = None
    reason_code: str | None = Field(default=None, min_length=1, max_length=80)
    retryable: bool = False
    next_action: SummaryTypeNextAction | None = None


class SummaryTypeCatalogResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    catalog_version: str = Field(min_length=1, max_length=64)
    resolved_locale: str = Field(min_length=1, max_length=35)
    entries: list[SummaryTypeCatalogEntryV1] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def validate_snapshot_order(self) -> Self:
        if any(entry.catalog_version != self.catalog_version for entry in self.entries):
            raise ValueError("summary type entries must use the response catalog version")
        if any(entry.resolved_locale != self.resolved_locale for entry in self.entries):
            raise ValueError("summary type entries must use the response locale")
        full_order = sorted(
            self.entries,
            key=lambda entry: (
                entry.group_rank,
                entry.full_rank,
                entry.template_key.encode("utf-8"),
            ),
        )
        if self.entries != full_order:
            raise ValueError("summary type entries are not in canonical full-catalog order")
        full_ranks = [(entry.catalog_group, entry.full_rank) for entry in self.entries]
        if len(full_ranks) != len(set(full_ranks)):
            raise ValueError("summary type full ranks must be unique inside each group")
        quick_entries = [entry for entry in self.entries if entry.quick_rank is not None]
        if len({entry.quick_rank for entry in quick_entries}) != len(quick_entries):
            raise ValueError("summary type quick ranks must be unique")
        if quick_entries != sorted(
            quick_entries,
            key=lambda entry: (entry.quick_rank, entry.template_key.encode("utf-8")),
        ):
            raise ValueError("summary type quick entries are not in canonical order")
        return self


class EnsureSummaryTypeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    idempotency_key: str = Field(min_length=16, max_length=200)
    output_language: SummaryOutputLanguage | None = None

    @field_validator("idempotency_key")
    @classmethod
    def require_ascii_idempotency_key(cls, value: str) -> str:
        if not value.isascii() or any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
            raise ValueError("idempotency_key must contain printable ASCII")
        return value


class RefreshSummaryTypeRequest(EnsureSummaryTypeRequest):
    model_config = ConfigDict(extra="forbid")

    expected_current_outcome_set_id: UUID | None = None
    template_id: UUID | None = None
    template_version: int = Field(ge=1)
    generation_options: dict[str, str | int | float | bool | None] = Field(
        default_factory=dict,
        max_length=16,
    )


class SummaryTypeAttemptStateV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt_id: UUID
    generation_state: SummaryTypeGenerationState
    reason_code: str | None = Field(default=None, min_length=1, max_length=80)
    retryable: bool = False
    next_action: SummaryTypeNextAction | None = None
    poll_after_ms: int | None = Field(default=None, ge=100, le=120000)


class SummaryCopyCapabilityV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["summary"] = "summary"
    authorized: bool = True
    outcome_set_id: UUID | None = None
    outcome_content_hash: str | None = Field(default=None, min_length=1, max_length=128)
    displayed_revision: UUID | None = None
    reason_code: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def validate_binding(self) -> Self:
        if self.authorized and not (
            self.outcome_set_id and self.outcome_content_hash and self.displayed_revision
        ):
            raise ValueError("authorized summary copy must bind an exact result")
        if not self.authorized and (
            not self.reason_code
            or self.outcome_set_id is not None
            or self.outcome_content_hash is not None
            or self.displayed_revision is not None
        ):
            raise ValueError("disabled summary copy must contain only a bounded reason")
        return self


class TranscriptCopyCapabilityV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["transcript"] = "transcript"
    authorized: bool = True
    source_revision: int | None = Field(default=None, ge=1)
    transcript_content_hash: str | None = Field(default=None, min_length=1, max_length=128)
    displayed_revision: str | None = Field(default=None, min_length=1, max_length=128)
    reason_code: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def validate_binding(self) -> Self:
        if self.authorized and not (
            self.source_revision and self.transcript_content_hash and self.displayed_revision
        ):
            raise ValueError("authorized transcript copy must bind an exact source")
        if not self.authorized and (
            not self.reason_code
            or self.source_revision is not None
            or self.transcript_content_hash is not None
            or self.displayed_revision is not None
        ):
            raise ValueError("disabled transcript copy must contain only a bounded reason")
        return self


CopyCapabilityV1 = Annotated[
    SummaryCopyCapabilityV1 | TranscriptCopyCapabilityV1,
    Field(discriminator="kind"),
]


class SummaryStateEventV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    event_id: UUID
    meeting_id: UUID
    template_key: str = Field(min_length=1, max_length=120)
    attempt_id: UUID | None = None
    state_version: int = Field(ge=1, le=9223372036854775807)
    current_outcome_set_id: UUID | None = None
    catalog_entry: SummaryTypeCatalogEntryV1
    copy_capability: CopyCapabilityV1


class SummaryTypeReadResponse(SummaryStateEventV1):
    model_config = ConfigDict(extra="forbid")

    outcome_set_id: UUID | None = None
    items: list["OutcomeItemView"] = Field(default_factory=list)
    protocol: dict[str, Any] | None = None
    attempt: SummaryTypeAttemptStateV1 | None = None


class UpdateDefaultSummaryTemplateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_key: str = Field(min_length=1, max_length=120)
    template_id: UUID | None = None
    template_version: int = Field(ge=1)


class CreateSummaryCandidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_key: str = Field(min_length=1, max_length=120)
    template_id: UUID | None = None
    template_version: int = Field(ge=1)
    expected_current_outcome_set_id: UUID | None = None
    request_intent: Annotated[SafeClientText, Field(max_length=64)] = "manual_format"
    request_intent_id: UUID | None = None
    output_language: SummaryOutputLanguage | None = None

    @field_validator("request_intent")
    @classmethod
    def validate_request_intent(cls, value: str) -> str:
        if value not in {"manual_format", "manual_refresh"}:
            raise ValueError("unsupported summary request intent")
        return value

    @model_validator(mode="after")
    def require_refresh_intent_id(self) -> Self:
        if self.request_intent == "manual_refresh" and self.request_intent_id is None:
            raise ValueError("manual refresh requires request_intent_id")
        if self.request_intent == "manual_format" and self.request_intent_id is not None:
            raise ValueError("manual format must not include request_intent_id")
        return self


class SummaryCandidateProvenance(BaseModel):
    source_result_id: UUID | None = None
    media_revision_id: UUID | None = None
    source_revision_label: Annotated[SafeClientText, Field(max_length=160)] | None = None
    template_id: UUID | None = None
    source_result_hash: Annotated[SafeClientText, Field(max_length=128)] | None = None
    template_key: Annotated[SafeClientText, Field(max_length=120)] | None = None
    template_version: int | None = Field(default=None, ge=1)
    generator_version: Annotated[SafeClientText, Field(max_length=120)] | None = None


class SummaryCandidateResponse(BaseModel):
    candidate_id: UUID
    state: SummaryCandidateProjectionState
    current_outcome_set_id: UUID | None = None
    poll_url: str
    outcome_set_id: UUID | None = None
    template_key: str | None = None
    template_name: str | None = None
    template_id: UUID | None = None
    template_version: int | None = None
    reason_code: SummaryCandidateReasonCode | None = None
    retryable: bool = False
    next_action: SummaryCandidateNextAction | None = None
    format_name: Annotated[SafeClientText, Field(max_length=120)] | None = None
    expires_at: datetime | None = None
    provenance: SummaryCandidateProvenance | None = None


class SummaryCandidateListResponse(BaseModel):
    candidates: list[SummaryCandidateResponse] = Field(default_factory=list, max_length=8)


class CreateMeetingShareInvitationRequest(BaseModel):
    can_comment: bool = False
    can_edit: bool = False
    model_config = ConfigDict(extra="forbid")

    address: str = Field(min_length=3, max_length=320)
    content_scope: ShareContentScope = "summary_only"
    can_download: bool = False
    can_export: bool = False

    @field_validator("address")
    @classmethod
    def validate_delivery_address(cls, value: str) -> str:
        normalized = value.strip().lower()
        local, separator, domain = normalized.rpartition("@")
        if not separator or not local or "." not in domain or domain.startswith("."):
            raise ValueError("invalid delivery address")
        return normalized

    @model_validator(mode="after")
    def forbid_summary_file_permissions(self) -> Self:
        if self.content_scope == "summary_only" and (self.can_download or self.can_export):
            raise ValueError("summary invitations cannot include recording artifacts")
        return self


class MeetingShareInvitationResponse(BaseModel):
    invitation_id: UUID
    status: ShareInvitationStatus
    expires_at: datetime
    content_scope: ShareContentScope
    can_comment: bool
    can_edit: bool


class ShareRecipientView(BaseModel):
    user_id: UUID
    display_label: str
    source: ShareRecipientSource = "workspace"
    recipient_type: ShareRecipientType = "workspace_member"
    freshness: ShareRecipientFreshness = "current"


class ShareRecipientListResponse(BaseModel):
    items: list[ShareRecipientView] = Field(default_factory=list, max_length=20)


class PublicShareSummaryResponse(BaseModel):
    meeting_label: str
    occurred_at: datetime
    duration_seconds: int = Field(ge=0)
    summary_sections: list[dict[str, object]] = Field(default_factory=list)
    protocol: dict[str, Any] | None = None


class PublicTranscriptTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speaker: str
    speaker_key: str = Field(pattern=r"^speaker-[1-9][0-9]*$")
    text: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    time: str


class PublicSpeakerInterval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_seconds: float = Field(ge=0, allow_inf_nan=False)
    end_seconds: float = Field(ge=0, allow_inf_nan=False)


class PublicSpeakerLane(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speaker_key: str = Field(pattern=r"^speaker-[1-9][0-9]*$")
    label: str
    confirmed: bool
    talk_time_percent: int = Field(ge=0, le=100)
    segments: list[PublicSpeakerInterval]


class PublicShareMeetingResponse(PublicShareSummaryResponse):
    model_config = ConfigDict(extra="forbid")
    transcript: list[PublicTranscriptTurn]
    speakers: list[PublicSpeakerLane]
    media_version: str = Field(pattern=r"^[0-9a-f]{24}$")
    playback_available: bool
    summary_source_stale: bool


class MeetingAccessState(BaseModel):
    can_comment: bool = False
    can_edit: bool = False
    state: AccessState
    label: str
    reason: str | None = None
    can_view: bool
    can_share: bool
    can_manage_team_visibility: bool
    can_download: bool
    can_export: bool
    content_scope: ShareContentScope = "full_meeting"
    can_view_full_meeting: bool = True


class ArtifactEgressState(BaseModel):
    artifact_class: ArtifactClass
    state: ArtifactEgressStateValue
    label: str
    reason: str | None = None
    action: ArtifactAction


class ShareGrantView(BaseModel):
    version: int = 1
    can_comment: bool = False
    can_edit: bool = False
    grant_id: UUID
    display_name: str
    role_label: Literal["Owner", "Team", "Can view"]
    status: ShareGrantStatus
    created_at: datetime
    audience_type: ShareAudienceType = "user"
    content_scope: ShareContentScope = "summary_only"
    expires_at: datetime | None = None


class ShareInvitationView(BaseModel):
    can_comment: bool = False
    can_edit: bool = False
    invitation_id: UUID
    status: ShareInvitationStatus
    created_at: datetime
    expires_at: datetime
    content_scope: ShareContentScope = "summary_only"
    display_label: str = Field(
        default_factory=lambda: "Invitation" if current_ui_lang() == "en" else "Приглашение"
    )


class SharePanelState(BaseModel):
    team_visibility: TeamVisibilityState
    active_grants: list[ShareGrantView] = Field(default_factory=list)
    active_invitations: list[ShareInvitationView] = Field(default_factory=list)
    can_manage_roles: bool = False
    copy_link_state: CopyLinkState
    public_link_state: PublicLinkState
    capability_state: ShareCapabilityState = "available"
    capability_reason: str | None = None
    external_invitation_state: ExternalInvitationState = "disabled"
    recipient_sources: list[Literal["workspace", "calendar"]] = Field(
        default_factory=lambda: ["workspace"]
    )


class MeetingActivityItem(BaseModel):
    event_id: UUID
    event_type: str
    actor_label: str
    artifact_class: ArtifactClass | None = None
    outcome: ActivityOutcome
    reason: str | None = None
    created_at: datetime


class MeetingActivityResponse(BaseModel):
    meeting_id: UUID
    redaction_state: Literal["metadata_only", "limited_by_policy"] = "metadata_only"
    items: list[MeetingActivityItem] = Field(default_factory=list)


class MeetingAccessResponse(BaseModel):
    meeting_id: UUID
    access: MeetingAccessState
    share: SharePanelState
    artifacts: list[ArtifactEgressState] = Field(default_factory=list)
    deletion_truth_copy: str


class CreateShareGrantRequest(BaseModel):
    can_comment: bool = False
    can_edit: bool = False
    model_config = ConfigDict(extra="forbid")

    grantee_user_id: UUID | None = None
    audience_type: ShareAudienceType = "user"
    audience_id: UUID | None = None
    content_scope: ShareContentScope = "summary_only"
    can_download: bool = False
    can_export: bool = False
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def normalize_legacy_recipient(self) -> Self:
        if self.grantee_user_id is not None:
            if self.audience_id is not None and self.audience_id != self.grantee_user_id:
                raise ValueError("recipient identifiers must match")
            self.audience_id = self.grantee_user_id
        if self.audience_type == "link" and self.audience_id is not None:
            raise ValueError("link audience must not include audience_id")
        if self.audience_type != "link" and self.audience_id is None:
            raise ValueError("non-link audience requires audience_id")
        return self


class ShareGrantResponse(BaseModel):
    grant: ShareGrantView
    share_url: str
    notification_status: Literal[
        "sent", "not_available", "failed", "outcome_unknown", "not_attempted"
    ] = "not_attempted"


class CreateExportPackageRequest(BaseModel):
    artifact_classes: list[ArtifactClass] = Field(min_length=1)


class ExportPackageExclusion(BaseModel):
    artifact_class: ArtifactClass
    policy_reason: str


class ExportPackageResponse(BaseModel):
    export_id: UUID
    status: ExportPackageStatus
    included_artifacts: list[ArtifactClass] = Field(default_factory=list)
    excluded_artifacts: list[ExportPackageExclusion] = Field(default_factory=list)


class ContentExportSelectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_scope: ContentExportScope
    format: ContentExportFormat
    processing_result_id: UUID
    outcome_set_id: UUID | None = None
    include_speaker_labels: bool = True
    include_timestamps: bool = True
    include_evidence: bool = True

    @model_validator(mode="before")
    @classmethod
    def reject_unknown_export_format(cls, value: Any) -> Any:
        if isinstance(value, dict):
            format_name = value.get("format")
            if format_name not in CONTENT_EXPORT_FORMATS:
                raise ProblemDetail(
                    status=422,
                    code="unsupported_export_format",
                    title="Unsupported export format",
                )
        return value

    @model_validator(mode="after")
    def validate_scope_format_compatibility(self) -> Self:
        if self.format not in CONTENT_EXPORT_FORMATS_BY_SCOPE[self.content_scope]:
            raise ProblemDetail(
                status=422,
                code="unsupported_export_combination",
                title="Unsupported export combination",
            )
        summary_requested = self.content_scope in {"summary", "combined"}
        if summary_requested != (self.outcome_set_id is not None):
            raise ProblemDetail(
                status=422,
                code="invalid_export_selection",
                title="Invalid export selection",
            )
        return self


class ContentExportReadiness(BaseModel):
    state: ContentExportReadinessState
    reason: str | None = None


class ContentExportDefaults(BaseModel):
    include_speaker_labels: bool = True
    include_timestamps: bool = True
    include_evidence: bool = True


class ContentExportCapabilityResponse(BaseModel):
    processing_result_id: UUID | None = None
    outcome_set_id: UUID | None = None
    transcript: ContentExportReadiness
    summary: ContentExportReadiness
    combined: ContentExportReadiness
    formats: dict[ContentExportScope, list[ContentExportFormat]]
    defaults: ContentExportDefaults = Field(default_factory=ContentExportDefaults)
    language: str | None = None
    duration_seconds: int


class GovernanceActionState(BaseModel):
    state: GovernanceState
    label: str
    reason: str | None = None
    destructive: bool = False


class GovernanceActionSummary(BaseModel):
    share: GovernanceActionState
    export: GovernanceActionState
    download: GovernanceActionState
    retention: GovernanceActionState
    delete: GovernanceActionState


class SlotState(BaseModel):
    state: SlotStateValue
    label: str
    reason: str | None = None
    # Template identity is part of the server-authoritative summary format
    # state.  The key alone is not enough for personal template revisions.
    template_id: UUID | None = None
    version: int | None = Field(default=None, ge=1)
    template_version: int | None = Field(default=None, ge=1)
    outcome_set_id: UUID | None = None


class MeetingFilterState(BaseModel):
    q: str | None = None
    status: MeetingReviewStatus | None = None
    access: AccessState | None = None
    sort: str = "updated_desc"


NotesActionAvailabilityState = Literal[
    "available",
    "not_found",
    "not_inferable",
    "processing",
    "blocked",
    "unavailable",
    "deferred",
    "unsafe",
]
NotesActionSourceBasis = Literal[
    "stored_output",
    "processing_status",
    "transcript_only",
    "policy_deferral",
    "not_supported",
    "blocked",
]
NotesActionReadinessImpact = Literal["closes_gap", "keeps_gap_open", "non_blocking"]
OutcomeTruthLabel = Literal["supported", "not_found", "not_inferable", "unsafe", "blocked"]
OutcomeEvidenceKind = Literal["segment", "timestamp", "category_state", "source_hint"]


class OutcomeSourceReferenceView(BaseModel):
    transcript_segment_id: UUID | None = None
    sequence: int | None = None
    start_seconds: float | None = Field(default=None, ge=0)
    end_seconds: float | None = Field(default=None, ge=0)
    speaker_label: str | None = None
    source_role: str | None = None
    evidence_kind: OutcomeEvidenceKind
    seekable: bool = False


class OutcomeItemView(BaseModel):
    category: str
    sequence: int = Field(ge=0)
    text: str | None = None
    owner_text: str | None = None
    due_date_text: str | None = None
    truth_label: OutcomeTruthLabel
    source_refs: list[OutcomeSourceReferenceView] = Field(default_factory=list)


class OutcomeProvenanceView(BaseModel):
    generator_kind: str
    generator_version: str
    generated_at: datetime | None = None
    latency_ms: int | None = Field(default=None, ge=0)


def _default_deferred_notes_category() -> "NotesActionCategoryState":
    return NotesActionCategoryState(
        state="deferred",
        label="Outcomes deferred",
        reason="Generated meeting outcomes are deferred until stored output is available.",
        readiness_impact="keeps_gap_open",
        copy_key="notes.outcomes.deferred",
    )


class NotesActionCategoryState(BaseModel):
    state: NotesActionAvailabilityState
    label: str
    reason: str
    readiness_impact: NotesActionReadinessImpact
    copy_key: str
    items: list[OutcomeItemView] = Field(default_factory=list)


class NotesActionTruthState(BaseModel):
    protocol: dict[str, Any] | None = None
    summary: NotesActionCategoryState
    key_points: NotesActionCategoryState = Field(default_factory=_default_deferred_notes_category)
    decisions: NotesActionCategoryState
    action_items: NotesActionCategoryState
    followups: NotesActionCategoryState
    risks: NotesActionCategoryState = Field(default_factory=_default_deferred_notes_category)
    questions: NotesActionCategoryState = Field(default_factory=_default_deferred_notes_category)
    evidence: NotesActionCategoryState = Field(default_factory=_default_deferred_notes_category)
    source_basis: NotesActionSourceBasis
    provenance: OutcomeProvenanceView | None = None


def default_notes_action_truth() -> NotesActionTruthState:
    category = _default_deferred_notes_category()
    return NotesActionTruthState(
        summary=category,
        key_points=category,
        decisions=category,
        action_items=category,
        followups=category,
        risks=category,
        questions=category,
        evidence=category,
        source_basis="policy_deferral",
    )


class MeetingUploadProgressState(BaseModel):
    status: str
    label: str
    uploaded_bytes: int = Field(ge=0)
    total_bytes: int = Field(ge=0)
    progress_percent: int | None = Field(default=None, ge=0, le=100)
    is_active: bool = False


class PlaybackPreparationState(BaseModel):
    state: PlaybackPreparationStateValue = "unavailable"
    reason_code: PlaybackPreparationReasonCode = "no_audio"
    label: str = Field(
        default_factory=lambda: "Audio is unavailable" if current_ui_lang() == "en" else "Аудио недоступно"
    )
    automatic_recovery: bool = False
    can_play: bool = False
    action: Literal["disabled"] = "disabled"


class MeetingListItem(BaseModel):
    meeting_id: UUID
    title: str
    title_version: str | None = None
    started_at: datetime | None = None
    uploaded_at: datetime | None = None
    ended_at: datetime | None = None
    recording_display_timezone_offset_minutes: int | None = None
    duration_seconds: int = Field(ge=0)
    source: MeetingSource = "desktop_recording"
    status: MeetingReviewStatus
    status_label: str
    status_reason: str | None = None
    primary_action: PrimaryAction
    transcript_available: bool = False
    diarization_available: bool = False
    notes_available: bool = False
    summary_status: str | None = None
    notes_action_truth: NotesActionTruthState = Field(default_factory=default_notes_action_truth)
    updated_at: datetime | None = None
    access: MeetingAccessState | None = None
    artifacts: list[ArtifactEgressState] = Field(default_factory=list)
    governance: GovernanceActionSummary
    custody: CustodyReadModel | None = None
    upload: MeetingUploadProgressState | None = None
    calendar_context: MeetingCalendarContextSummary | None = None
    previous_recurring_meeting: PreviousRecurringMeetingView | None = None
    playback: PlaybackPreparationState = Field(default_factory=PlaybackPreparationState)
    future_slots: list[SlotState] = Field(default_factory=list)
    _presentation_meeting_status: str | None = PrivateAttr(default=None)


class MeetingListResponse(BaseModel):
    items: list[MeetingListItem]
    filters: MeetingFilterState
    generated_at: datetime
    _has_more: bool = PrivateAttr(default=False)


class MeetingProvenance(BaseModel):
    media_revision_id: UUID | None = None
    local_media_revision_id: str | None = None
    source_roles: list[SourceRoleView] = Field(default_factory=list)
    processing_dependency: str | None = None
    content_policy: str = "authorized_detail_only"


class ProcessingReviewState(BaseModel):
    state: MeetingReviewStatus
    workflow_id: str | None = None
    attempt_ordinal: int = Field(default=1, ge=1)
    reprocess_available: bool = False
    stage: str | None = None
    reason_code: str | None = None
    reason_label: str | None = None
    content_available: bool = False
    transcript_available: bool = False
    diarization_available: bool = False
    summary_available: bool = False
    updated_at: datetime | None = None
    next_action: NextAction = "none"


class TranscriptSegmentView(BaseModel):
    segment_id: str
    sequence: int
    start_seconds: float
    end_seconds: float
    timestamp_label: str
    speaker_label: str
    source_role: SourceRoleView
    text: str
    speaker_key: str = ""
    attribution_state: Literal["confirmed", "unconfirmed", "unknown", "mixed", "uncertain"] = (
        "unknown"
    )
    result_state: Literal["accepted", "degraded_provider_result"] = "accepted"
    provider_speaker_key: str | None = None
    processing_result_id: UUID | None = None
    source_role_original: str | None = Field(default=None, exclude=True)
    confidence_label: str | None = None
    seekable: bool = False
    seek_seconds: float | None = None


class TranscriptSpeakerTurnView(BaseModel):
    turn_id: str
    sequence: int
    start_seconds: float
    end_seconds: float
    timestamp_label: str
    speaker_label: str
    source_role: SourceRoleView
    text: str
    speaker_key: str = ""
    attribution_state: Literal["confirmed", "unconfirmed", "unknown", "mixed", "uncertain"] = (
        "unknown"
    )
    result_state: Literal["accepted", "degraded_provider_result"] = "accepted"
    provider_speaker_key: str | None = None
    processing_result_id: UUID | None = None
    source_segment_ids: list[str] = Field(default_factory=list)
    overlap: bool = False
    confidence_label: str | None = None
    seekable: bool = False
    seek_seconds: float | None = None


class TranscriptReviewState(BaseModel):
    available: bool
    language: str | None = None
    degraded_reason: str | None = None
    search_enabled: bool = False
    segments: list[TranscriptSegmentView] = Field(default_factory=list)
    speaker_turns: list[TranscriptSpeakerTurnView] = Field(default_factory=list)
    result_state: Literal["accepted", "degraded_provider_result"] = "accepted"


class SpeakerLaneSegment(BaseModel):
    start_seconds: float
    end_seconds: float


class SpeakerLane(BaseModel):
    speaker_key: str
    label: str
    display_name: str | None = None
    talk_time_percent: int = Field(ge=0, le=100)
    source_roles: list[SourceRoleView] = Field(default_factory=list)
    segments: list[SpeakerLaneSegment] = Field(default_factory=list)
    confidence_label: str | None = None
    provider_speaker_key: str | None = None
    confirmed: bool = True
    can_rename: bool = True


class SpeakerReviewState(BaseModel):
    available: bool
    assignment_state: Literal["available", "reserved", "disabled", "conflict_future", "unavailable"]
    degraded_reason: str | None = None
    turns: list[TranscriptSpeakerTurnView] = Field(default_factory=list)
    speakers: list[SpeakerLane] = Field(default_factory=list)
    can_rename: bool = False
    result_state: Literal["accepted", "degraded_provider_result"] = "accepted"
    talk_time_label: str = Field(default_factory=_default_talk_time_label)


class CalendarRosterParticipantView(CalendarRosterSnapshotItem):
    pass


class CalendarRosterReviewState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    available: bool = False
    roster_state: CalendarContextRosterState = CalendarContextRosterState.NOT_AVAILABLE
    participant_count: int = Field(default=0, ge=0)
    source: Literal["calendar", "none"] = "none"
    participants: list[CalendarRosterParticipantView] = Field(default_factory=list, max_length=100)


class NotesReviewState(BaseModel):
    available: bool
    sections: list[dict] = Field(default_factory=list)
    unavailable_reason: Literal[
        "none",
        "not_requested",
        "processing",
        "generation_future",
        "partial_transcript",
        "policy_blocked",
    ]


class PlaybackReviewState(PlaybackPreparationState):
    available: bool = False
    duration_seconds: int = Field(default=0, ge=0)
    speed_options: list[float] = Field(default_factory=lambda: [0.75, 1.0, 1.25, 1.5, 2.0])
    unavailable_reason: PlaybackUnavailableReason = "none"
    playback_path: str | None = None
    policy_label: str = Field(
        default_factory=lambda: "Audio is unavailable" if current_ui_lang() == "en" else "Аудио недоступно"
    )
    source_mode: PlaybackSourceMode = "none"
    included_sources: list[SourceRoleView] = Field(default_factory=list)

    @model_validator(mode="after")
    def align_legacy_playback_fields(self) -> Self:
        # Older internal callers construct the review model with `available`.
        # Keep that compatibility while the durable API truth is `can_play`.
        if self.available and not self.can_play:
            self.can_play = True
            self.state = "available"
            self.reason_code = "canonical_ready"
        elif self.can_play and not self.available:
            self.available = True
        default_labels = {"Аудио недоступно", "Audio is unavailable"}
        if self.policy_label not in default_labels and self.label in default_labels:
            self.label = self.policy_label
        return self


class MeetingReviewResponse(BaseModel):
    meeting: MeetingListItem
    calendar_context: MeetingCalendarContextSummary | None = None
    calendar_context_detail: MeetingCalendarContextResponse | None = None
    provenance: MeetingProvenance
    processing: ProcessingReviewState
    transcript: TranscriptReviewState
    speakers: SpeakerReviewState
    calendar_roster: CalendarRosterReviewState | None = None
    notes: NotesReviewState
    notes_action_truth: NotesActionTruthState = Field(default_factory=default_notes_action_truth)
    playback: PlaybackReviewState
    governance: GovernanceActionSummary
    access: MeetingAccessState | None = None
    share: SharePanelState | None = None
    artifacts: list[ArtifactEgressState] = Field(default_factory=list)
    content_exports: ContentExportCapabilityResponse | None = None
    activity: MeetingActivityResponse | None = None
    deletion_truth_copy: str | None = None
    assistant: SlotState
    template: SlotState


class OriginCancellationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: UUID
    confirmation_boundary: str = Field(max_length=240)


class OriginCancellationReceipt(BaseModel):
    receipt_type: Literal["origin_cancellation"] = "origin_cancellation"
    request_id: UUID
    local_recording_id: str
    accepted_at: datetime
    phase: Literal["accepted"] = "accepted"


class RecordingLifecycleLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origins: list[Annotated[SafeClientText, Field(min_length=1, max_length=240)]] = Field(
        default_factory=list, max_length=100
    )
    meeting_ids: list[UUID] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def bounded_selection(self) -> Self:
        if not 1 <= len(self.origins) + len(self.meeting_ids) <= 100:
            raise ValueError("Select between 1 and 100 recordings")
        return self


class RecordingLifecycleEntry(BaseModel):
    target_type: Literal["own_origin", "meeting"]
    target_id: str
    state: Literal["allowed", "deletion_accepted", "canceled_before_creation", "unavailable"]
    meeting_id: UUID | None = None
    receipt: DeletionRequestResponse | OriginCancellationReceipt | None = None
