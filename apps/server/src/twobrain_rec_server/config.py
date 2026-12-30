import ipaddress
import os
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID

from pydantic import AliasChoices, AnyUrl, Field, PositiveInt, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

AUTH_SESSION_TTL_SECONDS = 30 * 86_400
AUTH_SENSITIVE_REAUTH_TTL_SECONDS = 15 * 60

ALLOWED_READINESS_VERDICTS = ("not_ready", "blocked", "infra_smoke_ready")
FORBIDDEN_READINESS_VERDICTS = (
    "production_ready",
    "user_rollout_ready",
    "internal_user_pilot_ready",
)
SMOKE_IDENTITY_CLASS = "internal_smoke"

LOCAL_DEV_SMOKE_IDS = {
    UUID("10000000-0000-0000-0000-000000000001"),
    UUID("20000000-0000-0000-0000-000000000001"),
    UUID("30000000-0000-0000-0000-000000000001"),
    UUID("40000000-0000-0000-0000-000000000001"),
}


class Settings(BaseSettings):
    """Runtime configuration for the ingest API."""

    model_config = SettingsConfigDict(
        env_prefix="TWOBRAIN_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,
        populate_by_name=True,
    )

    env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8080
    log_level: str = "INFO"
    web_runtime_enabled: bool = True
    agent_access_enabled: bool = False
    # Ограничения на одновременные вызовы MCP-инструментов (делят пул БД с веб-кабинетом).
    agent_access_calls_at_once: PositiveInt = Field(default=8, le=64)
    agent_access_calls_per_user: PositiveInt = Field(default=4, le=32)
    # Ссылки на официальные каталоги (заполняются после одобрения заявок) и репозиторий плагина.
    agent_access_claude_directory_url: AnyUrl | None = None
    agent_access_chatgpt_directory_url: AnyUrl | None = None
    agent_access_plugin_repo_url: AnyUrl = Field(
        default="https://github.com/yshishenya/graf-mcp-plugin"
    )
    # Необязательный HTTP/HTTPS-прокси только для загрузки CIMD-метаданных MCP-клиентов
    # (например, claude.ai и chatgpt.com с российского сервера ru-gpu: http://172.17.0.1:18081).
    agent_access_cimd_proxy_url: str | None = None
    calendar_allow_uncertified_yandex: bool = False

    database_url: str = (
        "postgresql+asyncpg://twobrain_rec:twobrain_rec@localhost:54329/twobrain_rec"
    )
    # Deployment-global prompt optimization uses the maintenance role only.
    prompt_optimization_database_url: str | None = None

    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "twobrain_rec"
    minio_secret_key: str = "twobrain_rec_dev_secret"
    minio_bucket: str = "twobrain-rec-ingest"
    minio_secure: bool = False
    strict_storage_scope: str | None = None
    strict_storage_recovery_directory: Path | None = None
    strict_storage_recovery_allow_legacy: bool = False
    strict_storage_recovery_file: Path | None = None
    strict_storage_recovery_id: UUID | None = None
    strict_storage_read_fence_directory: Path | None = None

    public_base_url: AnyUrl | None = None

    postgres_password_file: Path | None = None
    prompt_optimization_postgres_password_file: Path | None = None
    minio_access_key_file: Path | None = None
    minio_secret_key_file: Path | None = None
    smoke_credential_file: Path | None = None
    credential_encryption_key_file: Path | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "GRAF_CREDENTIAL_ENCRYPTION_KEY_FILE",
            "TWOBRAIN_CREDENTIAL_ENCRYPTION_KEY_FILE",
            "TWOBRAIN_CALENDAR_CREDENTIAL_KEY_FILE",
        ),
    )
    web_csrf_secret_file: Path | None = None

    smoke_identity_class: str | None = None
    smoke_organization_id: UUID | None = None
    smoke_workspace_id: UUID | None = None
    smoke_user_id: UUID | None = None
    smoke_device_id: UUID | None = None
    web_login_workspace_id: UUID | None = Field(
        default=None,
        description=(
            "Internal bootstrap workspace for public auth policy and organization lookup; "
            "never a public enrollment destination."
        ),
    )
    email_login_delivery_enabled: bool = False
    local_http_auth_cookie_enabled: bool = False
    local_email_login_code: str | None = None
    # Временный фиксированный 6-значный код только для одного изолированного демо-аккаунта
    # модераторов каталогов (Anthropic / OpenAI / Store). По умолчанию выключен;
    # без срока действия или после истечения review_demo_expires_at не работает.
    review_demo_email: str | None = None
    review_demo_code_hash: str | None = None
    review_demo_expires_at: datetime | None = None
    email_login_from_address: str | None = None
    email_login_from_name: str = "GRAF"
    postal_api_url: AnyUrl | None = None
    postal_api_key_file: Path | None = None
    postal_host_header: str | None = None
    postal_request_timeout_seconds: PositiveInt = Field(default=10)
    public_analytics_enabled: bool = False
    public_analytics_automatic_enabled: bool = False
    public_analytics_yandex_metrica_id: str | None = None
    public_analytics_validation_mode: str = "disabled"
    public_analytics_replay_enabled: bool = False
    public_analytics_consent_copy_version: str = "2026-10-22.1"
    product_analytics_enabled: bool = False
    product_analytics_validation_mode: str = "disabled"
    product_analytics_provider_mode: str = "disabled"
    # Level 1 of feature 273: the anonymous page aggregate keeps no identifier,
    # no device address and no link between visits, so it carries no personal
    # data and needs no consent. FR-009 requires the count on every public page
    # including visitors who gave no consent, and FR-012 needs it as the
    # denominator of the consent share, so it is on by default while the optional
    # levels stay off. Turning it off stops level 1 counting on public pages and
    # on web registration steps (FR-048) without touching those optional levels.
    product_analytics_anonymous_aggregate_enabled: bool = True
    # Exact connection addresses or CIDR networks owned by operators and test
    # stands. The request classifier reads the ASGI peer address only; forwarded
    # headers are not trusted for this exclusion.
    product_analytics_internal_hosts: Annotated[tuple[str, ...], NoDecode] = ()
    # Public campaign attribution is best-effort, but its durable reference table
    # must have a bounded admission rate even when callers send fresh labels.
    product_analytics_visit_attribution_admission_limit: PositiveInt = Field(default=10_000)
    product_analytics_visit_attribution_admission_window_seconds: PositiveInt = Field(default=3_600)
    product_analytics_posthog_enabled: bool = False
    product_analytics_posthog_host: AnyUrl | None = None
    product_analytics_posthog_project_key_file: Path | None = None
    product_analytics_posthog_autocapture_enabled: bool = True
    product_analytics_posthog_credential_suppression_enabled: bool = True
    product_analytics_posthog_web_direct_enabled: bool = True
    product_analytics_posthog_desktop_direct_enabled: bool = False
    product_analytics_yandex_all_pages_enabled: bool = False
    product_analytics_yandex_offline_enabled: bool = False
    product_analytics_yandex_counter_id: str | None = None
    product_analytics_yandex_oauth_token_file: Path | None = None
    product_analytics_yandex_inventory_version: str = "096.2026-07-09.1"
    product_analytics_rollback_mode: str = "none"
    product_analytics_replay_enabled: bool = False
    product_analytics_consent_copy_version: str = "2026-10-22.1"
    product_analytics_direct_desktop_egress_enabled: bool = False
    product_analytics_direct_desktop_egress_approved: bool = False
    product_analytics_legal_approved: bool = False
    product_analytics_privacy_approved: bool = False
    product_analytics_security_approved: bool = False
    product_analytics_qa_approved: bool = False
    product_analytics_disclosure_approved: bool = False
    product_analytics_dashboard_ready: bool = False
    product_analytics_provider_smoke_approved: bool = False
    product_analytics_rollback_approved: bool = False
    product_analytics_live_provider_delivery_approved: bool = False
    product_analytics_campaign_readiness_approved: bool = False

    mediascribe_base_url: AnyUrl | None = None
    mediascribe_api_key_file: Path | None = None
    mediascribe_request_timeout_seconds: PositiveInt = Field(default=30)
    mediascribe_diarize: bool = True
    mediascribe_summarize: bool = False
    langfuse_base_url: AnyUrl | None = None
    langfuse_public_key_file: Path | None = None
    langfuse_secret_key_file: Path | None = None
    langfuse_environment: str = "development"
    langfuse_release: str | None = None

    outcome_generation_enabled: bool = False
    outcome_prompt_label: str = "production"
    litellm_base_url: AnyUrl | None = None
    litellm_api_key_file: Path | None = None
    litellm_request_timeout_seconds: PositiveInt = Field(default=120)
    outcome_transcript_chunk_bytes: PositiveInt = Field(default=196_608)
    outcome_temporal_payload_bytes: PositiveInt = Field(default=262_144)
    outcome_transcript_max_bytes: PositiveInt = Field(default=8_388_608)
    prompt_optimization_enabled: bool = False

    share_workspace_audience_enabled: bool = False
    share_team_audience_enabled: bool = False
    share_public_links_enabled: bool = False
    share_public_links_abuse_gate_approved: bool = False
    share_external_invitations_enabled: bool = False
    share_invitation_ttl_seconds: PositiveInt = Field(default=604_800)

    processing_enabled: bool = False
    processing_poll_interval_seconds: PositiveInt = Field(default=5)
    processing_max_poll_attempts: PositiveInt = Field(default=120)
    processing_max_submit_audio_bytes: PositiveInt = Field(
        default=536_870_912,
        validation_alias=AliasChoices(
            "TWOBRAIN_PROCESSING_MAX_SUBMIT_AUDIO_BYTES",
            "TWOBRAIN_PROCESSING_MAX_IN_MEMORY_AUDIO_BYTES",
        ),
    )
    # Recovery limits are deliberately bounded in configuration so a bad
    # deployment value cannot turn a transient provider failure into an
    # unbounded retry loop or a busy-polling storm.
    processing_recovery_min_delay_seconds: PositiveInt = Field(default=5, le=900)
    processing_recovery_default_delay_seconds: PositiveInt = Field(default=30, le=900)
    processing_recovery_max_delay_seconds: PositiveInt = Field(default=900, le=3600)
    processing_recovery_deadline_seconds: PositiveInt = Field(default=14_400, le=86_400)
    processing_recovery_max_attempts: PositiveInt = Field(default=12, le=100)
    processing_recovery_jitter_ratio: float = Field(default=0.1, ge=0, le=0.25)
    temporal_address: str | None = None
    temporal_namespace: str = "default"
    temporal_task_queue: str = "twobrain-rec-processing"

    playback_normalization_enabled: bool = False
    playback_normalization_automatic_dispatch_enabled: bool = True
    playback_normalization_task_queue: str = "twobrain-rec-playback-normalization"
    playback_normalization_work_directory: Path = Path(
        "/var/lib/twobrain-rec/playback-normalization"
    )
    playback_normalization_probe_timeout_seconds: PositiveInt = Field(default=60)
    playback_normalization_activity_timeout_seconds: PositiveInt = Field(default=21_600)
    playback_normalization_workflow_timeout_seconds: PositiveInt = Field(default=43_200)
    playback_normalization_heartbeat_seconds: PositiveInt = Field(default=30)
    playback_normalization_reconcile_interval_seconds: PositiveInt = Field(default=60)
    playback_normalization_work_budget_bytes: PositiveInt = Field(default=6_442_450_944)
    playback_normalization_output_max_bytes: PositiveInt = Field(default=134_217_728)
    playback_normalization_work_reserve_bytes: PositiveInt = Field(default=268_435_456)
    playback_normalization_probe_stdout_max_bytes: PositiveInt = Field(default=262_144)
    playback_normalization_process_stderr_max_bytes: PositiveInt = Field(default=1_048_576)
    playback_normalization_max_streams: PositiveInt = Field(default=16)
    playback_normalization_max_audio_streams: PositiveInt = Field(default=8)
    playback_normalization_worker_concurrency: PositiveInt = Field(default=1)
    playback_normalization_workspace_page_size: PositiveInt = Field(default=50)
    playback_normalization_inventory_page_size: PositiveInt = Field(default=100)
    playback_normalization_dispatch_batch_size: PositiveInt = Field(default=25)
    playback_normalization_ffmpeg_path: Path = Path("/usr/bin/ffmpeg")
    playback_normalization_ffprobe_path: Path = Path("/usr/bin/ffprobe")

    max_recording_duration_seconds: PositiveInt = Field(default=14_400, le=14_400)
    max_track_bytes: PositiveInt = Field(default=2_684_354_560)
    max_package_bytes: PositiveInt = Field(default=5_368_709_120)
    max_upload_part_bytes: PositiveInt = Field(default=1_073_741_824)
    max_upload_spool_memory_bytes: PositiveInt = Field(default=8_388_608)
    # Billing/media lifecycle contract: an upload may never remain active
    # beyond the 24-hour hard lifetime, even if deployment env is misconfigured.
    upload_session_ttl_seconds: PositiveInt = Field(default=86_400, le=86_400)
    auth_session_ttl_seconds: PositiveInt = Field(default=AUTH_SESSION_TTL_SECONDS)
    auth_sensitive_reauth_ttl_seconds: PositiveInt = Field(
        default=AUTH_SENSITIVE_REAUTH_TTL_SECONDS,
        le=86_400,
    )
    web_csrf_secret: str = "twobrain_rec_dev_web_csrf_secret"
    share_identity_hash_secret: str = "twobrain_rec_dev_share_identity_hash_secret"
    share_identity_hash_secret_file: Path | None = None
    auth_callback_state_ttl_seconds: PositiveInt = Field(default=900)
    legacy_header_auth_enabled: bool = False
    # Opt-in. The first deployment must run a per-workspace dry-run and verify
    # a fresh backup before an operator enables destructive retention.
    retention_scheduler_enabled: bool = False
    # Second key: even after the scheduler is enabled, the first pass is a
    # dry-run until an operator explicitly allows destructive deletion.
    retention_scheduler_dry_run_only: bool = True
    retention_meeting_delete_after_days: PositiveInt | None = Field(default=365)
    retention_backup_expiry_days: PositiveInt | None = Field(default=30)
    retention_local_buffer_expiry_days: PositiveInt | None = Field(default=7)
    # Normal transcription-source purge is opt-in until product/privacy/legal
    # approve a concrete recovery policy; missing configuration is fail-closed.
    retention_source_audio_days: PositiveInt | None = Field(default=None)
    retention_source_audio_policy_version: str = "unconfigured"
    auth_storage_region_tag: str = "ru"
    auth_ru_local_storage_attested: bool = False

    # Billing is fail-closed until the merchant, legal and receipt gates are
    # explicitly enabled in the deployment environment.
    billing_checkout_enabled: bool = False
    billing_checkout_workspace_ids: frozenset[UUID] | None = None
    # Read-only provider observation never permits a money mutation.
    billing_provider_observation_enabled: bool = False
    billing_yookassa_base_url: AnyUrl | None = None
    # YooKassa uses the same API host for test and production shops. Keep the
    # selected shop environment explicit; inferring it from the URL is unsafe.
    billing_yookassa_environment: Literal["test", "production"] = "production"
    billing_yookassa_shop_id: str | None = None
    billing_yookassa_secret_file: Path | None = None
    billing_yookassa_webhook_secret_file: Path | None = None
    billing_referral_secret_file: Path | None = None
    billing_payment_method_encryption_key_file: Path | None = None
    billing_payment_method_key_version: str = "billing-v1"
    billing_payment_method_previous_key_file: Path | None = None
    billing_payment_method_previous_key_version: str = "billing-v1"
    billing_payment_method_previous_keys: str = ""
    billing_provider_floor_minor: int = 100
    billing_support_email: str | None = None
    # Fiscal receipt mapping is deliberately explicit: an unknown 54-ФЗ/VAT
    # setup must keep checkout fail-closed instead of guessing a legal default.
    billing_receipt_tax_system_code: int | None = None
    billing_receipt_vat_code: int | None = None
    billing_receipt_payment_subject: str = "service"
    billing_receipt_payment_mode: str = "full_payment"

    yandex_client_id: str = "twobrain-yandex-client-id"
    vk_client_id: str = "twobrain-vk-client-id"
    telegram_bot_name: str = "twobrain-telegram-bot"
    telegram_client_id: str = "twobrain-telegram-client-id"
    yandex_client_secret_file: Path | None = None
    vk_client_secret_file: Path | None = None
    telegram_client_secret_file: Path | None = None
    yandex_redirect_path: str = "/api/v1/auth/callback/yandex"
    vk_redirect_path: str = "/api/v1/auth/callback/vk"
    telegram_redirect_path: str = "/api/v1/auth/callback/telegram"
    auth_base_url: AnyUrl | None = None
    google_calendar_enabled: bool = False
    google_calendar_client_id: str | None = None
    google_calendar_client_secret_file: Path | None = None
    google_calendar_redirect_uri: str | None = None
    # --- Уведомления владельцу о новых сервисах ВКС и права глобального модератора ---
    # Путь к файлу с токеном отдельного Telegram-бота (сам токен в .env и git не кладём).
    # Если не задан — уведомления в Telegram просто отключены.
    meeting_detection_alert_telegram_bot_token_file: Path | None = None
    # ID чата или личный Telegram ID владельца, куда слать сообщения о новых кандидатах ВКС.
    # Например, личный ID пользователя или ID рабочей группы вида -100...
    meeting_detection_alert_telegram_chat_id: str | None = None
    # Необязательный HTTP/HTTPS-прокси только для запросов к api.telegram.org.
    meeting_detection_alert_telegram_proxy_url: str | None = None
    # С какого числа разных установок GRAF слать уведомление о новом домене или программе.
    meeting_detection_alert_min_installations: int = 2
    # С какой оценки «похожести на звонок» слать уведомление сразу (даже если установок мало).
    meeting_detection_alert_min_score: int = 6
    # Публичный https://-адрес сервера (например https://rec.2brain.pro).
    # К нему автоматически добавляется /admin/meeting-detection для кнопки-ссылки в уведомлении.
    meeting_detection_admin_base_url: str | None = None
    # Список UUID пользователей (внутренних ID аккаунта в таблице user_identities) через запятую.
    # Только эти аккаунты могут добавлять/выключать сервисы ВКС сразу для ВСЕХ клиентов GRAF.
    # Если пусто — глобальная модерация выключена (обычные админы компаний её не видят).
    meeting_detection_global_operator_user_ids: str = ""

    redact_headers: tuple[str, ...] = (
        "authorization",
        "cookie",
        "set-cookie",
        "x-content-sha256",
    )

    @field_validator(
        "public_base_url",
        "postal_api_url",
        "mediascribe_base_url",
        "langfuse_base_url",
        "litellm_base_url",
        "auth_base_url",
        "google_calendar_client_id",
        "google_calendar_client_secret_file",
        "google_calendar_redirect_uri",
        "web_login_workspace_id",
        "postal_host_header",
        "credential_encryption_key_file",
        "billing_payment_method_encryption_key_file",
        "billing_payment_method_previous_key_file",
        "web_csrf_secret_file",
        "share_identity_hash_secret_file",
        "billing_referral_secret_file",
        "langfuse_public_key_file",
        "langfuse_secret_key_file",
        "langfuse_release",
        "litellm_api_key_file",
        "prompt_optimization_database_url",
        "prompt_optimization_postgres_password_file",
        "public_analytics_yandex_metrica_id",
        "product_analytics_posthog_host",
        "product_analytics_posthog_project_key_file",
        "product_analytics_yandex_counter_id",
        "product_analytics_yandex_oauth_token_file",
        "meeting_detection_alert_telegram_proxy_url",
        "agent_access_cimd_proxy_url",
        mode="before",
    )
    @classmethod
    def empty_optional_string_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("agent_access_cimd_proxy_url")
    @classmethod
    def agent_access_cimd_proxy_url_requires_http_or_https(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlsplit(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("agent_access_cimd_proxy_url must use http:// or https:// with a host")
        return value.strip()

    @field_validator("database_url")
    @classmethod
    def database_url_requires_postgresql_asyncpg(cls, value: str) -> str:
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError("database_url must use PostgreSQL with the asyncpg driver")
        return value

    @field_validator("prompt_optimization_database_url")
    @classmethod
    def prompt_optimization_database_url_requires_postgresql_asyncpg(
        cls, value: str | None
    ) -> str | None:
        if value is not None and not value.startswith("postgresql+asyncpg://"):
            raise ValueError(
                "prompt_optimization_database_url must use PostgreSQL with the asyncpg driver"
            )
        if value is not None:
            try:
                username = unquote(urlsplit(value).username or "")
            except ValueError as exc:
                raise ValueError("prompt_optimization_database_url is invalid") from exc
            if username != "twobrain_rec_maintenance":
                raise ValueError(
                    "prompt_optimization_database_url must use the twobrain_rec_maintenance role"
                )
        return value

    @model_validator(mode="after")
    def validate_forwarded_allow_ips(self) -> "Settings":
        # Match Uvicorn's exact env source, independent of Pydantic overrides.
        value = os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1")
        try:
            for address in value.split(","):
                ipaddress.ip_address(address.strip())
        except ValueError as exc:
            raise ValueError("FORWARDED_ALLOW_IPS must contain only exact IP addresses") from exc
        return self

    @field_validator("product_analytics_internal_hosts", mode="before")
    @classmethod
    def parse_product_analytics_internal_hosts(cls, value: Any) -> tuple[str, ...]:
        """Parse comma-separated operator addresses or CIDR networks safely."""
        if value is None:
            return ()
        if isinstance(value, str):
            raw_values = value.replace("[", "").replace("]", "").replace('"', "").split(",")
        elif isinstance(value, (list, tuple, set, frozenset)):
            raw_values = value
        else:
            raise ValueError(
                "product_analytics_internal_hosts must be a list or comma-separated string"
            )
        normalized: list[str] = []
        for raw in raw_values:
            if not isinstance(raw, str):
                raise ValueError("product_analytics_internal_hosts entries must be strings")
            candidate = raw.strip()
            if not candidate:
                continue
            try:
                if "/" in candidate:
                    candidate = str(ipaddress.ip_network(candidate, strict=False))
                else:
                    candidate = str(ipaddress.ip_address(candidate))
            except ValueError as exc:
                raise ValueError(
                    f"product_analytics_internal_hosts contains an invalid address or network: {candidate}"
                ) from exc
            if candidate not in normalized:
                normalized.append(candidate)
        return tuple(normalized)

    @field_validator("public_analytics_validation_mode")
    @classmethod
    def validate_public_analytics_validation_mode(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"disabled", "render_only", "provider_smoke"}:
            raise ValueError(
                "public_analytics_validation_mode must be disabled, render_only, or provider_smoke"
            )
        return normalized

    @field_validator("product_analytics_validation_mode")
    @classmethod
    def validate_product_analytics_validation_mode(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"disabled", "render_only", "provider_smoke", "live_safe", "local_only"}:
            raise ValueError(
                "product_analytics_validation_mode must be disabled, render_only, provider_smoke, live_safe, or local_only"
            )
        return normalized

    @field_validator("product_analytics_provider_mode")
    @classmethod
    def validate_product_analytics_provider_mode(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"disabled", "posthog_primary", "parallel_measurement"}:
            raise ValueError(
                "product_analytics_provider_mode must be disabled, posthog_primary, or parallel_measurement"
            )
        return normalized

    @field_validator("product_analytics_rollback_mode")
    @classmethod
    def validate_product_analytics_rollback_mode(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {
            "none",
            "posthog_delivery_disabled",
            "posthog_autocapture_disabled",
            "yandex_disabled",
            "all_disabled",
        }:
            raise ValueError(
                "product_analytics_rollback_mode must be none, posthog_delivery_disabled, "
                "posthog_autocapture_disabled, yandex_disabled, or all_disabled"
            )
        return normalized

    @model_validator(mode="after")
    def validate_local_only_analytics(self) -> "Settings":
        if (
            self.product_analytics_validation_mode == "local_only"
            and not self.product_analytics_local_only_configuration_valid()
        ):
            raise ValueError("local_only requires enabled analytics and disabled providers, egress and replay")
        return self

    @model_validator(mode="after")
    def validate_source_retention_safety(self) -> "Settings":
        if self.retention_source_audio_days is not None and (
            not self.retention_source_audio_policy_version.strip()
            or self.retention_source_audio_policy_version == "unconfigured"
        ):
            raise ValueError("source audio retention requires an explicit policy version")
        return self

    @model_validator(mode="after")
    def validate_playback_normalization_safety(self) -> "Settings":
        if not self.playback_normalization_enabled:
            return self
        if not self.playback_normalization_task_queue.strip():
            raise ValueError("playback normalization task queue must be explicit")
        if self.playback_normalization_task_queue == self.temporal_task_queue:
            raise ValueError("playback normalization task queue must be isolated from processing")
        if self.playback_normalization_worker_concurrency != 1:
            raise ValueError("playback normalization worker concurrency must be exactly 1")
        if self.playback_normalization_workspace_page_size != 50:
            raise ValueError("playback normalization workspace page must remain exactly 50")
        if self.playback_normalization_inventory_page_size != 100:
            raise ValueError("playback normalization inventory page must remain exactly 100")
        if self.playback_normalization_dispatch_batch_size != 25:
            raise ValueError("playback normalization dispatch batch must remain exactly 25")
        if self.playback_normalization_max_streams != 16:
            raise ValueError("playback normalization stream limit must remain exactly 16")
        if self.playback_normalization_max_audio_streams != 8:
            raise ValueError("playback normalization audio stream limit must remain exactly 8")
        if self.playback_normalization_probe_stdout_max_bytes != 262_144:
            raise ValueError("playback normalization probe stdout cap must remain exactly 256 KiB")
        if self.playback_normalization_process_stderr_max_bytes != 1_048_576:
            raise ValueError("playback normalization process stderr cap must remain exactly 1 MiB")
        if self.playback_normalization_output_max_bytes != 134_217_728:
            raise ValueError("playback normalization output cap must remain exactly 128 MiB")
        required_work_budget = (
            self.max_package_bytes
            + self.playback_normalization_output_max_bytes
            + self.playback_normalization_work_reserve_bytes
        )
        if self.playback_normalization_work_budget_bytes < required_work_budget:
            raise ValueError(
                "playback normalization work budget is below accepted package plus reserves"
            )
        if (
            self.playback_normalization_probe_timeout_seconds
            >= self.playback_normalization_activity_timeout_seconds
            or self.playback_normalization_activity_timeout_seconds
            > self.playback_normalization_workflow_timeout_seconds
        ):
            raise ValueError("playback normalization timeout ordering is unsafe")
        if (
            self.playback_normalization_heartbeat_seconds
            >= self.playback_normalization_reconcile_interval_seconds
        ):
            raise ValueError("playback normalization heartbeat must be shorter than reconciliation")
        if self.env.lower() == "production":
            if not self.temporal_address:
                raise ValueError("production playback normalization requires temporal_address")
            if not self.playback_normalization_work_directory.is_absolute():
                raise ValueError(
                    "production playback normalization work directory must be absolute"
                )
            if not self.playback_normalization_ffmpeg_path.is_absolute():
                raise ValueError("production playback normalization ffmpeg path must be absolute")
            if not self.playback_normalization_ffprobe_path.is_absolute():
                raise ValueError("production playback normalization ffprobe path must be absolute")
        return self

    @model_validator(mode="after")
    def validate_processing_recovery_safety(self) -> "Settings":
        if self.processing_enabled and not self.mediascribe_diarize:
            raise ValueError("enabled processing requires MediaScribe diarization")
        if (
            self.processing_recovery_min_delay_seconds
            > self.processing_recovery_default_delay_seconds
        ):
            raise ValueError("processing recovery minimum delay must not exceed the default delay")
        if (
            self.processing_recovery_default_delay_seconds
            > self.processing_recovery_max_delay_seconds
        ):
            raise ValueError("processing recovery default delay must not exceed the maximum delay")
        if self.processing_recovery_max_attempts < 1:
            raise ValueError("processing recovery must allow at least one attempt")
        return self

    @model_validator(mode="after")
    def validate_outcome_generation_safety(self) -> "Settings":
        if self.outcome_transcript_chunk_bytes != 196_608:
            raise ValueError("outcome transcript chunks must remain exactly 192 KiB")
        if self.outcome_temporal_payload_bytes != 262_144:
            raise ValueError("outcome Temporal payload ceiling must remain exactly 256 KiB")
        if self.outcome_transcript_max_bytes != 8_388_608:
            raise ValueError("outcome transcript snapshot ceiling must remain exactly 8 MiB")
        if self.outcome_transcript_chunk_bytes >= self.outcome_temporal_payload_bytes:
            raise ValueError(
                "outcome transcript chunk must remain below serialized payload ceiling"
            )
        if not (self.outcome_generation_enabled or self.prompt_optimization_enabled):
            return self
        prompt_label = self.outcome_prompt_label.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", prompt_label):
            raise ValueError("outcome prompt label is invalid")
        if prompt_label == "latest":
            raise ValueError("outcome prompt label must pin an explicit deployment label")
        if self.env == "production" and prompt_label != "production":
            raise ValueError("production outcome generation requires the production prompt label")
        capability = (
            "outcome generation" if self.outcome_generation_enabled else "prompt optimization"
        )
        if self.temporal_address is None:
            raise ValueError(f"{capability} requires temporal_address")
        if self.litellm_base_url is None or self.litellm_api_key_file is None:
            raise ValueError(f"{capability} requires the LiteLLM URL and API key file")
        if self.litellm_base_url.scheme != "https":
            raise ValueError(f"{capability} requires an HTTPS LiteLLM URL")
        if any(
            (
                self.litellm_base_url.username,
                self.litellm_base_url.password,
                self.litellm_base_url.query,
                self.litellm_base_url.fragment,
            )
        ):
            raise ValueError(f"{capability} requires a credential-free LiteLLM base URL")
        if self.langfuse_base_url is None:
            raise ValueError(f"{capability} requires langfuse_base_url")
        if self.langfuse_public_key_file is None or self.langfuse_secret_key_file is None:
            raise ValueError(f"{capability} requires Langfuse public and secret key files")
        if not self.langfuse_environment.strip():
            raise ValueError(f"{capability} requires a Langfuse environment")
        if self.prompt_optimization_enabled and (
            self.prompt_optimization_database_url is None
            or self.prompt_optimization_postgres_password_file is None
        ):
            raise ValueError(
                "prompt optimization requires the maintenance database URL and password file"
            )
        return self

    @model_validator(mode="after")
    def load_share_identity_hash_secret(self) -> "Settings":
        if (
            not self.share_external_invitations_enabled
            or self.share_identity_hash_secret_file is None
        ):
            return self
        if not self.share_identity_hash_secret_file.is_file():
            raise ValueError("share identity hash secret file is missing or unreadable")
        secret = self.share_identity_hash_secret_file.read_text(encoding="utf-8").strip()
        if not secret:
            raise ValueError("share identity hash secret file must be non-empty")
        self.share_identity_hash_secret = secret
        return self

    @model_validator(mode="after")
    def validate_recording_sharing_safety(self) -> "Settings":
        if self.share_team_audience_enabled:
            raise ValueError("team sharing requires a canonical workspace team directory")
        if self.share_public_links_enabled and self.public_base_url is None:
            raise ValueError("public meeting links require public_base_url")
        if self.share_public_links_enabled and not self.share_public_links_abuse_gate_approved:
            raise ValueError("public meeting links require the shared ingress abuse gate")
        if not self.share_external_invitations_enabled:
            return self
        if self.temporal_address is None:
            raise ValueError("external meeting invitations require temporal_address")
        if not self.email_login_delivery_enabled:
            raise ValueError("external meeting invitations require email delivery")
        if self.credential_encryption_key_file is None:
            raise ValueError("external meeting invitations require credential encryption key")
        if self.public_base_url is None:
            raise ValueError("external meeting invitations require public_base_url")
        return self

    @model_validator(mode="after")
    def validate_billing_payment_method_keyring_settings(self) -> "Settings":
        version_re = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,31}")
        for field_name, version in (
            ("billing_payment_method_key_version", self.billing_payment_method_key_version),
            (
                "billing_payment_method_previous_key_version",
                self.billing_payment_method_previous_key_version,
            ),
        ):
            if not version_re.fullmatch(version):
                raise ValueError(f"{field_name} is invalid")
        if (
            self.billing_payment_method_encryption_key_file is not None
            and self.billing_payment_method_key_version == "billing-v1"
        ):
            raise ValueError(
                "billing_payment_method_encryption_key_file requires "
                "billing_payment_method_key_version other than billing-v1"
            )
        if (
            self.billing_payment_method_previous_key_file is not None
            and self.billing_payment_method_previous_key_version
            == self.billing_payment_method_key_version
        ):
            raise ValueError(
                "billing_payment_method_previous_key_version must differ from "
                "billing_payment_method_key_version when previous key file is configured"
            )
        if self.billing_payment_method_previous_keys.strip():
            from twobrain_rec_server.billing.payment_methods import (
                PaymentMethodEncryptionError,
                parse_previous_billing_key_specs,
            )

            try:
                specs = parse_previous_billing_key_specs(self.billing_payment_method_previous_keys)
            except PaymentMethodEncryptionError as exc:
                raise ValueError(f"billing_payment_method_previous_keys is invalid: {exc}") from exc
            reserved = {self.billing_payment_method_key_version}
            if self.billing_payment_method_previous_key_file is not None:
                reserved.add(self.billing_payment_method_previous_key_version)
            for version, _path in specs:
                if version in reserved:
                    raise ValueError(
                        "billing_payment_method_previous_keys contains a duplicate key version"
                    )
        return self

    @model_validator(mode="after")
    def validate_billing_safety(self) -> "Settings":
        observation_enabled = (
            self.billing_provider_observation_enabled or self.billing_checkout_enabled
        )
        if not observation_enabled:
            return self
        if self.legacy_header_auth_enabled:
            raise ValueError("enabled billing observation cannot use legacy header authentication")
        if (
            self.billing_yookassa_base_url is None
            or self.billing_yookassa_base_url.scheme != "https"
        ):
            raise ValueError("enabled billing observation requires an HTTPS YooKassa base URL")
        if not self.billing_yookassa_shop_id or self.billing_yookassa_secret_file is None:
            raise ValueError(
                "enabled billing observation requires YooKassa shop and provider secret file"
            )
        billing_secrets: list[tuple[str, str]] = []
        for field_name, path in (
            ("billing_yookassa_secret_file", self.billing_yookassa_secret_file),
        ):
            if not path.is_file() or not path.read_text(encoding="utf-8").strip():
                raise ValueError(f"enabled billing requires a non-empty {field_name}")
            billing_secrets.append((field_name, path.read_text(encoding="utf-8").strip()))
        if self.env.lower() == "production":
            placeholder_values = {"replace-me", "changeme", "password", "secret", "default"}
            for field_name, value in billing_secrets:
                if (
                    len(value) < 32
                    or value.lower() in placeholder_values
                    or value.lower().startswith("synthetic")
                ):
                    raise ValueError(
                        f"production billing secret must be at least 32 characters and non-placeholder: {field_name}"
                    )
        if self.billing_yookassa_webhook_secret_file is None:
            raise ValueError("enabled billing observation requires a webhook secret file")
        webhook_path = self.billing_yookassa_webhook_secret_file
        if not webhook_path.is_file() or not webhook_path.read_text(encoding="utf-8").strip():
            raise ValueError(
                "enabled billing requires a non-empty billing_yookassa_webhook_secret_file"
            )
        if self.env.lower() == "production":
            value = webhook_path.read_text(encoding="utf-8").strip()
            placeholder_values = {"replace-me", "changeme", "password", "secret", "default"}
            if (
                len(value) < 32
                or value.lower() in placeholder_values
                or value.lower().startswith("synthetic")
            ):
                raise ValueError(
                    "production billing secret must be at least 32 characters and non-placeholder: "
                    "billing_yookassa_webhook_secret_file"
                )
        if not self.billing_checkout_enabled:
            return self
        if self.public_base_url is None or self.public_base_url.scheme != "https":
            raise ValueError("enabled billing requires an HTTPS public_base_url")
        if self.billing_referral_secret_file is None:
            raise ValueError("enabled billing requires a referral secret file")
        for field_name, path in (
            ("billing_referral_secret_file", self.billing_referral_secret_file),
        ):
            if not path.is_file() or not path.read_text(encoding="utf-8").strip():
                raise ValueError(f"enabled billing requires a non-empty {field_name}")
            if self.env.lower() == "production":
                value = path.read_text(encoding="utf-8").strip()
                placeholder_values = {"replace-me", "changeme", "password", "secret", "default"}
                if (
                    len(value) < 32
                    or value.lower() in placeholder_values
                    or value.lower().startswith("synthetic")
                ):
                    raise ValueError(
                        f"production billing secret must be at least 32 characters and non-placeholder: {field_name}"
                    )
        if (
            not self.billing_support_email
            or any(char in self.billing_support_email for char in "\r\n")
            or not _is_valid_email_address(self.billing_support_email)
        ):
            raise ValueError("enabled billing requires a safe support email")
        if self.billing_provider_floor_minor < 100:
            raise ValueError("billing provider floor must be at least 100 minor units")
        if self.billing_receipt_tax_system_code not in {1, 2, 3, 4, 5, 6}:
            raise ValueError("enabled billing requires an approved receipt tax system code")
        if self.billing_receipt_vat_code not in {1, 2, 3, 4, 5, 6}:
            raise ValueError("enabled billing requires an approved receipt VAT code")
        if self.billing_receipt_payment_subject not in {"service", "commodity"}:
            raise ValueError("billing receipt payment subject is invalid")
        if self.billing_receipt_payment_mode != "full_payment":
            raise ValueError("only full_payment receipt mode is supported")
        return self

    @model_validator(mode="after")
    def validate_production_safety(self) -> "Settings":
        if self.env.lower() != "production":
            return self
        if self.calendar_allow_uncertified_yandex:
            raise ValueError("production cannot enable uncertified Yandex Calendar")
        if self.public_analytics_enabled and self.public_analytics_yandex_metrica_id is None:
            raise ValueError(
                "production public analytics requires public_analytics_yandex_metrica_id"
            )
        if self.public_analytics_yandex_metrica_id is not None:
            counter_id = self.public_analytics_yandex_metrica_id.strip()
            lowered_counter_id = counter_id.lower()
            placeholder_markers = (
                "test",
                "replace",
                "changeme",
                "google",
                "gtm",
                "ga4",
                "measurement",
            )
            if not counter_id.isdigit() or any(
                marker in lowered_counter_id for marker in placeholder_markers
            ):
                raise ValueError(
                    "production public_analytics_yandex_metrica_id must be a real numeric Yandex counter ID"
                )
        if self.product_analytics_enabled and self.product_analytics_validation_mode == "disabled":
            raise ValueError("production product analytics requires a non-disabled validation mode")
        if (
            self.product_analytics_enabled
            and self.product_analytics_provider_mode == "disabled"
            and self.product_analytics_validation_mode != "local_only"
        ):
            raise ValueError("production product analytics requires an explicit provider mode")
        if (
            self.product_analytics_validation_mode == "live_safe"
            and not self.product_analytics_live_provider_delivery_allowed()
        ):
            raise ValueError(
                "live-safe product analytics provider delivery requires legal/privacy/security/QA/disclosure/"
                "dashboard/provider-smoke/rollback approval gates"
            )
        if self.product_analytics_posthog_enabled:
            if self.product_analytics_posthog_host is None:
                raise ValueError(
                    "production PostHog product analytics requires product_analytics_posthog_host"
                )
            if self.product_analytics_posthog_project_key_file is None:
                raise ValueError(
                    "production PostHog product analytics requires product_analytics_posthog_project_key_file"
                )
            if (
                self.product_analytics_posthog_autocapture_enabled
                and not self.product_analytics_posthog_credential_suppression_enabled
            ):
                raise ValueError("production PostHog autocapture requires credential suppression")
        if (
            self.product_analytics_posthog_desktop_direct_enabled
            and not self.product_analytics_direct_desktop_egress_enabled
        ):
            raise ValueError("PostHog desktop-direct route requires direct desktop egress gate")
        if (
            self.product_analytics_yandex_all_pages_enabled
            or self.product_analytics_yandex_offline_enabled
        ):
            if self.product_analytics_yandex_counter_id is None:
                raise ValueError(
                    "production Yandex product analytics requires product_analytics_yandex_counter_id"
                )
            yandex_counter_id = self.product_analytics_yandex_counter_id.strip()
            lowered_yandex_counter_id = yandex_counter_id.lower()
            if not yandex_counter_id.isdigit() or any(
                marker in lowered_yandex_counter_id
                for marker in ("test", "replace", "changeme", "google", "gtm")
            ):
                raise ValueError(
                    "production product_analytics_yandex_counter_id must be a real numeric Yandex counter ID"
                )
        if (
            self.product_analytics_yandex_offline_enabled
            and self.product_analytics_yandex_oauth_token_file is None
        ):
            raise ValueError(
                "production Yandex offline upload requires product_analytics_yandex_oauth_token_file"
            )
        if self.product_analytics_direct_desktop_egress_enabled and not (
            self.product_analytics_direct_desktop_egress_approved
            and self.product_analytics_live_provider_delivery_allowed()
        ):
            raise ValueError(
                "direct desktop product analytics egress requires legal/security/QA/provider approval"
            )
        required_secret_files = {
            "postgres_password_file": self.postgres_password_file,
            "prompt_optimization_postgres_password_file": self.prompt_optimization_postgres_password_file,
            "minio_access_key_file": self.minio_access_key_file,
            "minio_secret_key_file": self.minio_secret_key_file,
            "smoke_credential_file": self.smoke_credential_file,
            "mediascribe_api_key_file": self.mediascribe_api_key_file,
            "credential_encryption_key_file": self.credential_encryption_key_file,
            "billing_payment_method_previous_key_file": self.billing_payment_method_previous_key_file,
            "share_identity_hash_secret_file": (
                self.share_identity_hash_secret_file
                if self.share_external_invitations_enabled
                else None
            ),
            "web_csrf_secret_file": (
                self.web_csrf_secret_file if self.web_runtime_enabled else None
            ),
            "billing_referral_secret_file": (
                self.billing_referral_secret_file if self.billing_checkout_enabled else None
            ),
            "billing_yookassa_secret_file": (
                self.billing_yookassa_secret_file
                if self.billing_provider_observation_enabled or self.billing_checkout_enabled
                else None
            ),
            "billing_yookassa_webhook_secret_file": (
                self.billing_yookassa_webhook_secret_file
                if self.billing_provider_observation_enabled or self.billing_checkout_enabled
                else None
            ),
            "product_analytics_posthog_project_key_file": self.product_analytics_posthog_project_key_file,
            "product_analytics_yandex_oauth_token_file": self.product_analytics_yandex_oauth_token_file,
            "langfuse_public_key_file": self.langfuse_public_key_file,
            "langfuse_secret_key_file": self.langfuse_secret_key_file,
            "litellm_api_key_file": self.litellm_api_key_file,
        }
        for field_name, path in required_secret_files.items():
            if path is None:
                continue
            if not path.is_file():
                raise ValueError(
                    f"production Docker secret file is missing or unreadable: {field_name}"
                )
            try:
                with path.open("r", encoding="utf-8"):
                    pass
            except OSError as exc:
                raise ValueError(
                    f"production Docker secret file is missing or unreadable: {field_name}"
                ) from exc
        if self.outcome_generation_enabled or self.prompt_optimization_enabled:
            ai_secret_files = {
                "langfuse_public_key_file": self.langfuse_public_key_file,
                "langfuse_secret_key_file": self.langfuse_secret_key_file,
                "litellm_api_key_file": self.litellm_api_key_file,
            }
            for field_name, path in ai_secret_files.items():
                if path is None or path.read_text(encoding="utf-8").strip() == "":
                    raise ValueError(f"production AI secret file must be non-empty: {field_name}")
        if self.processing_enabled and not self.temporal_address:
            raise ValueError("production processing requires temporal_address")
        if (
            self.mediascribe_api_key_file is not None
            and self.mediascribe_api_key_file.read_text(encoding="utf-8").strip() == ""
        ):
            raise ValueError("production MediaScribe API key file must be non-empty")
        if (
            self.credential_encryption_key_file is not None
            and self.credential_encryption_key_file.read_text(encoding="utf-8").strip() == ""
        ):
            raise ValueError("production credential encryption key file must be non-empty")
        if (
            self.billing_payment_method_key_version != "billing-v1"
            and self.billing_payment_method_encryption_key_file is None
        ):
            raise ValueError(
                "production billing payment method key rotation requires "
                "billing_payment_method_encryption_key_file so credential_encryption_key_file stays intact"
            )
        if self.billing_payment_method_encryption_key_file is not None:
            current_billing_key_raw = (
                self.billing_payment_method_encryption_key_file.read_bytes().strip()
            )
            if not current_billing_key_raw:
                raise ValueError(
                    "production billing payment method encryption key file must be non-empty"
                )
            from cryptography.fernet import Fernet

            try:
                Fernet(current_billing_key_raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "production billing payment method encryption key file must contain a valid Fernet key"
                ) from exc
        if self.billing_payment_method_previous_key_file is not None:
            previous_key_raw = self.billing_payment_method_previous_key_file.read_bytes().strip()
            if not previous_key_raw:
                raise ValueError(
                    "production billing payment method previous key file must be non-empty"
                )
            from cryptography.fernet import Fernet

            try:
                Fernet(previous_key_raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "production billing payment method previous key file must contain a valid Fernet key"
                ) from exc
        if self.billing_payment_method_previous_keys.strip():
            from cryptography.fernet import Fernet

            from twobrain_rec_server.billing.payment_methods import (
                parse_previous_billing_key_specs,
            )

            for version, key_path in parse_previous_billing_key_specs(
                self.billing_payment_method_previous_keys
            ):
                key_raw = key_path.read_bytes().strip()
                if not key_raw:
                    raise ValueError(
                        f"production billing payment method previous key file must be non-empty: {version}"
                    )
                try:
                    Fernet(key_raw)
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"production billing payment method previous key file must contain a valid Fernet key: {version}"
                    ) from exc
        if self.share_external_invitations_enabled and (
            self.share_identity_hash_secret_file is None
            or self.share_identity_hash_secret_file.read_text(encoding="utf-8").strip() == ""
        ):
            raise ValueError("production share identity hash secret file must be non-empty")
        if self.email_login_delivery_enabled:
            if self.web_login_workspace_id is None:
                raise ValueError(
                    "production email login delivery requires web_login_workspace_id "
                    "as an internal bootstrap"
                )
            if self.postal_api_url is None:
                raise ValueError("production email login delivery requires postal_api_url")
            if self.postal_api_key_file is None:
                raise ValueError("production email login delivery requires postal_api_key_file")
            if self.email_login_from_address is None or not _is_valid_email_address(
                self.email_login_from_address
            ):
                raise ValueError(
                    "production email login delivery requires a valid email_login_from_address"
                )
            if not self.postal_api_key_file.is_file():
                raise ValueError(
                    "production Docker secret file is missing or unreadable: postal_api_key_file"
                )
            if self.postal_api_key_file.read_text(encoding="utf-8").strip() == "":
                raise ValueError("production Postal API key file must be non-empty")
        if self.postgres_password_file is not None:
            postgres_password = self.postgres_password_file.read_text(encoding="utf-8").strip()
            self.database_url = self.database_url.replace(
                "__POSTGRES_PASSWORD__", quote(postgres_password, safe="")
            )
        if self.prompt_optimization_postgres_password_file is not None:
            maintenance_password = self.prompt_optimization_postgres_password_file.read_text(
                encoding="utf-8"
            ).strip()
            if self.prompt_optimization_database_url is not None:
                self.prompt_optimization_database_url = (
                    self.prompt_optimization_database_url.replace(
                        "__POSTGRES_PASSWORD__", quote(maintenance_password, safe="")
                    )
                )
        if self.minio_access_key_file is not None:
            self.minio_access_key = self.minio_access_key_file.read_text(encoding="utf-8").strip()
        if self.minio_secret_key_file is not None:
            self.minio_secret_key = self.minio_secret_key_file.read_text(encoding="utf-8").strip()
        if self.web_runtime_enabled and self.web_csrf_secret_file is not None:
            self.web_csrf_secret = self.web_csrf_secret_file.read_text(encoding="utf-8").strip()
        provider_secret_files = {
            "yandex_client_secret_file": self.yandex_client_secret_file,
            "vk_client_secret_file": self.vk_client_secret_file,
            "telegram_client_secret_file": self.telegram_client_secret_file,
        }
        for field_name, path in provider_secret_files.items():
            if path is None:
                continue
            if not path.is_file():
                raise ValueError(
                    f"production Docker secret file is missing or unreadable: {field_name}"
                )
            if path.read_text(encoding="utf-8").strip() == "":
                raise ValueError(
                    f"production auth provider secret file must be non-empty: {field_name}"
                )
        placeholder_values = {"replace-me", "changeme", "password", "secret", "default"}
        insecure_client_ids = {
            self.yandex_client_id.lower(),
            self.vk_client_id.lower(),
            self.telegram_client_id.lower(),
            self.telegram_bot_name.lower(),
        }
        if insecure_client_ids.intersection(placeholder_values):
            raise ValueError("production auth provider IDs must be explicit and non-placeholder")
        unsafe_hosts = ("localhost", "127.0.0.1", "0.0.0.0", "::1")
        if any(host in self.database_url for host in unsafe_hosts):
            raise ValueError(
                "production database_url must not point at localhost or wildcard hosts"
            )
        if self.prompt_optimization_database_url is not None:
            prompt_database_host = urlsplit(self.prompt_optimization_database_url).hostname
            if prompt_database_host is None or prompt_database_host in unsafe_hosts:
                raise ValueError(
                    "production prompt_optimization_database_url must not point at localhost or wildcard hosts"
                )
        if self.minio_endpoint.split(":", maxsplit=1)[0] in unsafe_hosts:
            raise ValueError(
                "production minio_endpoint must not point at localhost or wildcard hosts"
            )
        dev_secrets = {
            "twobrain_rec",
            "twobrain_rec_dev_secret",
            "twobrain_rec_dev_web_csrf_secret",
            "minioadmin",
            "password",
            "changeme",
        }
        if self.minio_access_key in dev_secrets or self.minio_secret_key in dev_secrets:
            raise ValueError("production MinIO API credentials must not use development defaults")
        if self.web_runtime_enabled and (
            self.web_csrf_secret in dev_secrets or len(self.web_csrf_secret) < 32
        ):
            raise ValueError("production web_csrf_secret must be explicit and non-placeholder")
        if self.share_external_invitations_enabled and (
            self.share_identity_hash_secret in dev_secrets
            or self.share_identity_hash_secret.startswith("twobrain_rec_dev_")
            or len(self.share_identity_hash_secret) < 32
        ):
            raise ValueError(
                "production share_identity_hash_secret must be explicit when external invitations are enabled"
            )
        root_markers = ("root", "admin")
        if any(marker in self.minio_access_key.lower() for marker in root_markers):
            raise ValueError("production MinIO API access key must not be a root/admin credential")
        if (
            self.smoke_identity_class is not None
            and self.smoke_identity_class != SMOKE_IDENTITY_CLASS
        ):
            raise ValueError("production smoke identity class must be internal_smoke")
        if self.auth_storage_region_tag.strip().lower() != "ru":
            raise ValueError("production auth storage region must be ru")
        if not self.auth_ru_local_storage_attested:
            raise ValueError("production auth RU-local storage attestation is required")
        smoke_ids = (
            self.smoke_organization_id,
            self.smoke_workspace_id,
            self.smoke_user_id,
            self.smoke_device_id,
        )
        if any(
            identifier in LOCAL_DEV_SMOKE_IDS for identifier in smoke_ids if identifier is not None
        ):
            raise ValueError(
                "production smoke identity/device must not reuse local development seed identifiers"
            )
        return self

    @model_validator(mode="after")
    def validate_review_demo_settings(self) -> "Settings":
        fields = (self.review_demo_email, self.review_demo_code_hash, self.review_demo_expires_at)
        if not any(fields):
            return self
        if not all(fields):
            raise ValueError(
                "review_demo_email, review_demo_code_hash, and review_demo_expires_at must all be set together"
            )
        email = (self.review_demo_email or "").strip().lower()
        local_part, sep, domain_part = email.partition("@")
        if (
            not sep
            or "@" in domain_part
            or not local_part
            or "." not in domain_part
            or any(ch.isspace() for ch in email)
            or len(email) > 240
        ):
            raise ValueError("review_demo_email must be a valid email address")
        code_hash = (self.review_demo_code_hash or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", code_hash):
            raise ValueError("review_demo_code_hash must be a 64-character hex SHA-256 digest")
        expires_at = self.review_demo_expires_at
        if expires_at is None or expires_at.tzinfo is None:
            raise ValueError("review_demo_expires_at must be timezone-aware (UTC)")
        # Жёсткий верхний предел 14 дней, чтобы временный демо-код нельзя было задать «навсегда».
        if expires_at - datetime.now(UTC) > timedelta(days=14, minutes=5):
            raise ValueError("review_demo_expires_at must not exceed 14 days from startup")
        self.review_demo_email = email
        self.review_demo_code_hash = code_hash
        return self

    def product_analytics_local_only_configuration_valid(self) -> bool:
        return (
            self.product_analytics_enabled
            and self.product_analytics_validation_mode == "local_only"
            and self.product_analytics_provider_mode == "disabled"
            and not any((
                self.product_analytics_posthog_enabled,
                self.product_analytics_yandex_all_pages_enabled,
                self.product_analytics_yandex_offline_enabled,
                self.product_analytics_posthog_desktop_direct_enabled,
                self.product_analytics_direct_desktop_egress_enabled,
                self.product_analytics_replay_enabled,
            ))
        )

    def product_analytics_live_provider_delivery_allowed(self) -> bool:
        return (
            self.product_analytics_validation_mode != "local_only"
            and self.product_analytics_live_provider_delivery_approved
            and self.product_analytics_legal_approved
            and self.product_analytics_privacy_approved
            and self.product_analytics_security_approved
            and self.product_analytics_qa_approved
            and self.product_analytics_disclosure_approved
            and self.product_analytics_dashboard_ready
            and self.product_analytics_provider_smoke_approved
            and self.product_analytics_rollback_approved
            and self.product_analytics_rollback_mode == "none"
        )


def _is_valid_email_address(value: str) -> bool:
    stripped = value.strip()
    if not stripped or "@" not in stripped or len(stripped) > 240:
        return False
    local, _, domain = stripped.partition("@")
    if not local or not domain or "." not in domain:
        return False
    if domain.startswith(".") or domain.endswith("."):
        return False
    unsafe_domains = {"localhost", "local", "example.com", "example.test"}
    return domain.lower() not in unsafe_domains


@lru_cache
def get_settings() -> Settings:
    return Settings()
