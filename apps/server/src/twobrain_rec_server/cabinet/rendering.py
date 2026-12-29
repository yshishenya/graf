from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from html import escape
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import UUID

from twobrain_rec_server.api.schemas import (
    MeetingListItem,
    MeetingListResponse,
    MeetingReviewResponse,
    NotesActionCategoryState,
    OutcomeItemView,
    OutcomeSourceReferenceView,
    PlaybackReviewState,
    PreviousRecurringMeetingView,
    SpeakerLane,
    SpeakerReviewState,
    TranscriptSegmentView,
    TranscriptSpeakerTurnView,
)
from twobrain_rec_server.auth.account_merge import MergePreview
from twobrain_rec_server.auth.redirects import safe_billing_return_path
from twobrain_rec_server.auth.workspace_onboarding import (
    WorkspaceAccessView,
    WorkspaceJoinOfferView,
)
from twobrain_rec_server.billing.notification_preferences import NotificationPreferences
from twobrain_rec_server.cabinet import view_models as cabinet_view_models
from twobrain_rec_server.cabinet.auth_rendering import (
    render_email_code_page as render_email_code_page,
)
from twobrain_rec_server.cabinet.auth_rendering import (
    render_login_page as render_login_page,
)
from twobrain_rec_server.cabinet.auth_rendering import (
    render_signup_page as render_signup_page,
)
from twobrain_rec_server.cabinet.deletion_rendering import (
    render_deletion_report_fragment as render_deletion_report_fragment,
)
from twobrain_rec_server.cabinet.deletion_rendering import (
    render_deletion_report_page as render_deletion_report_page,
)
from twobrain_rec_server.cabinet.rendering_shared import (
    _base_path,
    _copy_convention,
    _page_shell,
    _settings_path,
    _ui_text,
)
from twobrain_rec_server.cabinet.result_visibility import (
    ordered_outcome_sections,
    protocol_row_text,
    protocol_sections,
    protocol_topic_parts,
    rendered_outcome_items,
    rendered_transcript_rows,
)
from twobrain_rec_server.cabinet.review_policy_rendering import (
    _render_activity,
    _render_artifacts,
    _render_delete_action,
    _render_delete_confirmation,
)
from twobrain_rec_server.cabinet.templates import (
    render_icon,
    render_template,
    trusted_component_html,
)
from twobrain_rec_server.cabinet.user_time import (
    format_user_datetime,
    local_datetime,
    user_time_element,
)
from twobrain_rec_server.deletion.report import BOUNDED_DELETE_COPY
from twobrain_rec_server.domain.languages import (
    current_ui_lang,
    current_ui_locale,
    protocol_display_lang,
)
from twobrain_rec_server.domain.media_filenames import MANUAL_MEDIA_UPLOAD_ACCEPT
from twobrain_rec_server.i18n import t, t_plural
from twobrain_rec_server.outcomes.models import PROTOCOL_ABOUT_GENERATOR_VERSION
from twobrain_rec_server.outcomes.templates import (
    BUILT_IN_BY_KEY,
    BUILT_IN_TEMPLATES,
    localized_template_name,
    localized_template_purpose,
)

MEETING_LIST_PAGE_SIZE = 50
MEETING_LIST_MAX_LIMIT = 1000
# Пока идет обработка, список обновляется сначала часто, потом реже.
MEETING_LIST_POLL_FAST_STEPS = 60
MEETING_LIST_POLL_MEDIUM_STEPS = 160


def meeting_list_poll_interval_seconds(step: int) -> int:
    if step < MEETING_LIST_POLL_FAST_STEPS:
        return 1
    if step < MEETING_LIST_POLL_MEDIUM_STEPS:
        return 3
    return 10


@dataclass(frozen=True, slots=True)
class ManualUploadLimits:
    """Реальные ограничения загрузки с сервера; None означает «не знаем точно»."""

    max_bytes: int | None = None
    max_duration_seconds: int | None = None


def manual_upload_limits_from_settings(settings: object) -> ManualUploadLimits:
    def positive_int(name: str) -> int | None:
        value = getattr(settings, name, None)
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None

    return ManualUploadLimits(
        max_bytes=positive_int("max_upload_part_bytes"),
        max_duration_seconds=positive_int("max_recording_duration_seconds"),
    )


def format_decimal_bytes(value: int) -> str:
    """Размер в байтах, КБ, МБ, ГБ, ТБ по основанию 1000, как в остальном кабинете."""
    amount = float(max(0, value))
    is_en = current_ui_lang() == "en"
    units = ("B", "KB", "MB", "GB", "TB") if is_en else ("байт", "КБ", "МБ", "ГБ", "ТБ")
    unit = units[0]
    for unit in units:
        if round(amount, 2) < 1000 or unit == units[-1]:
            break
        amount /= 1000
    label = f"{amount:.2f}".rstrip("0").rstrip(".")
    if not is_en:
        label = label.replace(".", ",")
    return f"{label} {unit}"


@dataclass(frozen=True, slots=True)
class AccountMergePresentation:
    current_provider_labels: tuple[str, ...]
    other_provider_labels: tuple[str, ...]
    connected_provider_labels: tuple[str, ...]
    workspace_summary: str
    data_summary: str
    preview_fingerprint: str


_PROVIDER_LINK_OUTCOMES = {
    "callback_verified": {
        "title": "Вход подтвержден",
        "detail": "Провайдер подтвердил вход. Завершите подключение в GRAF.",
        "kind": "success",
    },
    "confirmed": {
        "title": "Способ входа подключен",
        "detail": "Способ входа подключен к текущему профилю.",
        "kind": "success",
    },
    "provider_link_denied": {
        "title": "Подключение отклонено",
        "detail": "Провайдер не подтвердил подключение. Данные профиля не изменены.",
        "kind": "error",
    },
    "provider_link_invalid": {
        "title": "Ссылка недействительна",
        "detail": "Начните подключение заново: прежняя ссылка не подходит.",
        "kind": "error",
    },
    "provider_link_expired": {
        "title": "Срок подключения истек",
        "detail": "Данные профиля не изменены. Начните подключение заново.",
        "kind": "error",
    },
    "provider_link_reused": {
        "title": "Подтверждение уже использовано",
        "detail": "Для безопасности это подтверждение нельзя повторить. Начните подключение заново.",
        "kind": "error",
    },
    "provider_link_unavailable": {
        "title": "Подключение временно недоступно",
        "detail": "Данные профиля не изменены. Выберите другой способ входа или попробуйте позже.",
        "kind": "error",
    },
    "provider_link_conflict": {
        "title": "Нужно проверить профили",
        "detail": "Этот способ входа уже связан с другим профилем.",
        "kind": "error",
    },
    "merge_blocked": {
        "title": "Подключение остановлено",
        "detail": "Текущее состояние профилей требует отдельного действия. Данные не изменены.",
        "kind": "error",
    },
    "merge_cancelled": {
        "title": "Профили оставлены раздельно",
        "detail": "Профили остались раздельными. Способ входа не подключен к текущему профилю.",
        "kind": "success",
    },
    "reauth_required": {
        "title": "Нужно войти снова",
        "detail": "Войдите снова, затем повторите подключение. Данные профиля не изменены.",
        "kind": "error",
    },
}

_PROVIDER_UNLINK_OUTCOMES = {
    "success": {
        "title": "Способ входа отключен",
        "detail": "Остальные подтвержденные способы входа сохранены.",
        "kind": "success",
    },
    "reauth_required": {
        "title": "Нужно войти снова",
        "detail": "Войдите снова, затем повторите отключение. Способы входа не изменены.",
        "kind": "error",
    },
    "recovery_path_required": {
        "title": "Сначала подключите другой способ входа",
        "detail": "Этот способ нельзя отключить, пока нет другого подтвержденного способа восстановления.",
        "kind": "error",
    },
    "not_found": {
        "title": "Способ входа уже недоступен",
        "detail": "Обновите страницу: возможно, способ входа уже был отключен.",
        "kind": "error",
    },
    "unavailable": {
        "title": "Не удалось отключить способ входа",
        "detail": "Данные не изменены. Попробуйте еще раз позже.",
        "kind": "error",
    },
}


_PROVIDER_LINK_OUTCOMES_EN = {
    "callback_verified": {
        "title": "Sign-in verified",
        "detail": "The provider confirmed your sign-in. Complete connecting this method in GRAF.",
        "kind": "success",
    },
    "confirmed": {
        "title": "Sign-in method connected",
        "detail": "This sign-in method has been connected to your current account.",
        "kind": "success",
    },
    "provider_link_denied": {
        "title": "Connection declined",
        "detail": "The provider did not approve the connection. Your account was not changed.",
        "kind": "error",
    },
    "provider_link_invalid": {
        "title": "Invalid link",
        "detail": "Start connecting again: the previous link is no longer valid.",
        "kind": "error",
    },
    "provider_link_expired": {
        "title": "Connection expired",
        "detail": "Your account was not changed. Please start connecting again.",
        "kind": "error",
    },
    "provider_link_reused": {
        "title": "Verification already used",
        "detail": "For security, this confirmation cannot be reused. Please start connecting again.",
        "kind": "error",
    },
    "provider_link_unavailable": {
        "title": "Connection temporarily unavailable",
        "detail": "Your account was not changed. Choose another sign-in method or try again later.",
        "kind": "error",
    },
    "provider_link_conflict": {
        "title": "Check your accounts",
        "detail": "This sign-in method is already linked to another account.",
        "kind": "error",
    },
    "merge_blocked": {
        "title": "Connection paused",
        "detail": "These accounts require a separate step before linking. No data was changed.",
        "kind": "error",
    },
    "merge_cancelled": {
        "title": "Accounts kept separate",
        "detail": "Your accounts remain separate. This sign-in method was not linked to your current account.",
        "kind": "success",
    },
    "reauth_required": {
        "title": "Sign in again",
        "detail": "Sign in again, then retry connecting this method. Your account was not changed.",
        "kind": "error",
    },
}

_PROVIDER_UNLINK_OUTCOMES_EN = {
    "success": {
        "title": "Sign-in method disconnected",
        "detail": "Your other verified sign-in methods remain connected.",
        "kind": "success",
    },
    "reauth_required": {
        "title": "Sign in again",
        "detail": "Sign in again, then retry disconnecting. Your sign-in methods were not changed.",
        "kind": "error",
    },
    "recovery_path_required": {
        "title": "Connect another sign-in method first",
        "detail": "This method cannot be disconnected until you have another verified recovery method.",
        "kind": "error",
    },
    "not_found": {
        "title": "Sign-in method no longer available",
        "detail": "Refresh the page: this sign-in method may already be disconnected.",
        "kind": "error",
    },
    "unavailable": {
        "title": "Could not disconnect sign-in method",
        "detail": "No changes were made. Please try again later.",
        "kind": "error",
    },
}


def _provider_link_outcome(result: str | None) -> dict[str, str] | None:
    aliases = {
        "verified": "callback_verified",
        "denied": "provider_link_denied",
        "invalid": "provider_link_invalid",
        "expired": "provider_link_expired",
        "reused": "provider_link_reused",
        "unavailable": "provider_link_unavailable",
    }
    key = aliases.get(result or "", result or "")
    outcomes = _PROVIDER_LINK_OUTCOMES_EN if current_ui_lang() == "en" else _PROVIDER_LINK_OUTCOMES
    return outcomes.get(key)


def _provider_unlink_outcome(result: str | None) -> dict[str, str] | None:
    outcomes = _PROVIDER_UNLINK_OUTCOMES_EN if current_ui_lang() == "en" else _PROVIDER_UNLINK_OUTCOMES
    return outcomes.get(result or "")


def _count_label(value: int, one: str, few: str, many: str, en_one: str | None = None, en_other: str | None = None) -> str:
    if current_ui_lang() == "en" and en_one is not None and en_other is not None:
        return f"{value} {t_plural(value, one, few, many, en_one, en_other)}"
    return f"{value} {cabinet_view_models._russian_count_word(value, one, few, many)}"


def _account_merge_provider_labels(provider_ids: tuple[str, ...]) -> tuple[str, ...]:
    labels = (
        cabinet_view_models.provider_link_label(
            provider_id, fallback=t("Способ входа", "Sign-in method")
        )
        for provider_id in provider_ids
    )
    return tuple(dict.fromkeys(labels))


def account_merge_provider_label(provider_id: str | None) -> str:
    if provider_id in {"email", "email_link", "email_magic_link"}:
        return "Email"
    return cabinet_view_models.provider_link_label(
        provider_id, fallback=t("способ входа", "sign-in method")
    )


def account_merge_presentation(preview: MergePreview | None) -> AccountMergePresentation | None:
    if preview is None:
        return None
    current_provider_labels = _account_merge_provider_labels(preview.survivor_provider_ids)
    other_provider_labels = _account_merge_provider_labels(preview.source_provider_ids)
    connected_provider_labels = tuple(
        dict.fromkeys((*current_provider_labels, *other_provider_labels))
    )
    counts = preview.counts
    workspace_summary = t(
        "Одно личное пространство. Корпоративные пространства останутся доступными "
        "по приглашению или участию.",
        "One personal workspace. Organization workspaces remain accessible "
        "by invitation or membership.",
    )
    preserved_counts = tuple(
        _count_label(int(value), one, few, many, en_one, en_other)
        for value, one, few, many, en_one, en_other in (
            (counts.meetings, "встреча", "встречи", "встреч", "meeting", "meetings"),
            (counts.recordings, "запись", "записи", "записей", "recording", "recordings"),
            (counts.artifacts, "файл", "файла", "файлов", "file", "files"),
            (
                counts.processing,
                "результат обработки",
                "результата обработки",
                "результатов обработки",
                "processing result",
                "processing results",
            ),
        )
        if value
    )
    data_summary = (
        t(
            "Сохранятся: {items}.",
            "Will be preserved: {items}.",
            items=", ".join(preserved_counts),
        )
        if preserved_counts
        else t(
            "Во втором профиле нет встреч, записей и файлов.",
            "The other account has no meetings, recordings, or files.",
        )
    )
    return AccountMergePresentation(
        current_provider_labels=current_provider_labels,
        other_provider_labels=other_provider_labels,
        connected_provider_labels=connected_provider_labels,
        workspace_summary=workspace_summary,
        data_summary=data_summary,
        preview_fingerprint=preview.fingerprint,
    )


def render_meeting_list_page(
    response: MeetingListResponse,
    *,
    embedded: bool = False,
    calendar_surface: cabinet_view_models.CalendarSettingsSurfaceView | None = None,
    display_timezone: str = "UTC",
    csrf_token: str | None = None,
    poll_url: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    profile=None,
    limit: int = MEETING_LIST_PAGE_SIZE,
    poll_step: int = 0,
    upload_limits: ManualUploadLimits | None = None,
    onboarding_quickstart=None,
) -> str:
    query_value = " ".join((response.filters.q or "").split())
    sort_value = cabinet_view_models.normalize_meeting_list_sort(response.filters.sort)
    active_filter_count = int(bool(response.filters.status)) + int(bool(response.filters.access))
    quickstart_html = (
        trusted_component_html(
            render_template(
                "cabinet/fragments/onboarding_quickstart.html",
                quickstart=onboarding_quickstart,
                csrf_token=csrf_token,
            ),
            source="meeting_list.onboarding_quickstart",
        )
        if onboarding_quickstart is not None
        else None
    )
    return _page_shell(
        t("Мои встречи", "My meetings"),
        embedded=embedded,
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        profile=profile,
        content_template="cabinet/pages/meeting_list_content.html",
        filter_action=_base_path(embedded),
        filter_reset_url=f"{_base_path(embedded)}?sort={sort_value}",
        onboarding_quickstart=quickstart_html,
        list_region=trusted_component_html(
            _render_meeting_list_region(
                response,
                embedded=embedded,
                csrf_token=csrf_token,
                poll_url=poll_url,
                limit=limit,
                poll_step=poll_step,
            ),
            source="meeting_list.region",
        ),
        delete_dialog=trusted_component_html(
            _render_list_delete_dialog(), source="meeting_list.delete_dialog"
        ),
        manual_upload=trusted_component_html(
            _render_manual_upload_fragment(
                embedded=embedded,
                csrf_token=csrf_token,
                upload_limits=upload_limits,
            ),
            source="meeting_list.manual_upload",
        ),
        sort_label=cabinet_view_models.sort_label(sort_value),
        query_value=query_value,
        status_value=response.filters.status or "",
        access_value=response.filters.access or "",
        sort_value=sort_value,
        filters_active=bool(query_value or active_filter_count),
        active_filter_count=active_filter_count,
        filter_label=(
            t("Фильтры: {count}", "Filters: {count}", count=active_filter_count)
            if active_filter_count
            else t("Фильтры", "Filters")
        ),
        upcoming_content=trusted_component_html(
            _render_home_upcoming(
                response,
                calendar_surface=calendar_surface,
                embedded=embedded,
                display_timezone=display_timezone,
            ),
            source="meeting_list.upcoming_recurring",
        ),
    )


def render_demo_meeting_page(
    demo: dict[str, object],
    *,
    embedded: bool = False,
    csrf_token: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    profile=None,
) -> str:
    return _page_shell(
        str(demo.get("title") or t("Пример встречи", "Sample meeting")),
        embedded=embedded,
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        profile=profile,
        content_template="cabinet/pages/demo_meeting_content.html",
        demo=demo,
    )


def render_shared_with_me_page(
    items: tuple[cabinet_view_models.SharedWithMeMeetingItem, ...],
    *,
    embedded: bool = False,
    csrf_token: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    profile=None,
) -> str:
    return _page_shell(
        t("Поделились со мной", "Shared with me"),
        embedded=embedded,
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        profile=profile,
        active_nav="shared-with-me",
        content_template="cabinet/pages/shared_with_me_list_content.html",
        items=items,
    )


def render_meeting_unavailable_page(
    *,
    embedded: bool = False,
    csrf_token: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    profile=None,
) -> str:
    return _page_shell(
        t("Встреча больше недоступна", "Meeting is no longer available"),
        embedded=embedded,
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        profile=profile,
        content_template="cabinet/pages/meeting_unavailable_content.html",
        meeting_list_href=_base_path(embedded),
    )


def render_shared_summary_unavailable_page(*, temporary: bool = False) -> str:
    return _page_shell(
        t("Итоги недоступны", "AI Notes unavailable"), embedded=False,
        content_template="cabinet/pages/shared_summary_unavailable_content.html",
        temporary=temporary,
    )


def render_share_invitation_unavailable_page() -> str:
    return _page_shell(
        t("Приглашение недоступно", "Invitation unavailable"),
        embedded=False,
        content_template="cabinet/pages/share_invitation_content.html",
        invitation_available=False,
        meeting_list_href=_base_path(False),
    )


def render_share_invitation_accept_page(
    *,
    share_token: str,
    workspace_id: str,
    csrf_token: str | None,
    meeting_title: str | None = None,
    meeting_occurred_at: datetime | None = None,
    meeting_time_is_upload: bool = False,
    meeting_duration_seconds: int | None = None,
    invitation_expires_at: datetime | None = None,
    content_scope: str = "summary_only",
    authenticated: bool = False,
    post_login_next_path: str = "/meetings",
    magic_action: str | None = None,
    magic_state: str | None = None,
    magic_csrf_token: str | None = None,
    auto_accept: bool = False,
    email_mismatch: bool = False,
    invited_email: str | None = None,
    current_email: str | None = None,
    link_email_href: str = "/settings/account",
    current_share_path: str | None = None,
) -> str:
    return _page_shell(
        t("Приглашение на встречу", "Meeting invitation"),
        embedded=False,
        csrf_token=csrf_token,
        content_template="cabinet/pages/share_invitation_content.html",
        accept_action=(
            f"/api/v1/cabinet/share-invitations/{share_token}/accept?workspace_id={workspace_id}"
        ),
        request_access_action=(
            f"/api/v1/cabinet/share-invitations/{share_token}/request-access?workspace_id={workspace_id}"
        ),
        share_token=share_token,
        share_workspace_id=workspace_id,
        current_share_path=current_share_path
        or f"/share-invitations/{share_token}?workspace_id={workspace_id}",
        invitation_available=meeting_title is not None,
        meeting_list_href=_base_path(False),
        meeting_title=meeting_title,
        meeting_occurred_at=meeting_occurred_at,
        meeting_time_is_upload=meeting_time_is_upload,
        meeting_duration_seconds=meeting_duration_seconds,
        invitation_expires_at=invitation_expires_at,
        content_scope=content_scope,
        authenticated=authenticated,
        login_href=f"/login?{urlencode({'next': post_login_next_path})}",
        magic_action=magic_action,
        magic_state=magic_state,
        magic_csrf_token=magic_csrf_token,
        auto_accept=auto_accept,
        email_mismatch=email_mismatch,
        invited_email=invited_email,
        current_email=current_email,
        link_email_href=link_email_href,
    )


def render_summary_sharing_form(*, meeting_id, csrf_token, template_key, share_workspace_id=None, link=None, batch=None, error=None, idempotency_key=None) -> str:
    from uuid import uuid4

    action = f"/api/v1/cabinet/meetings/{meeting_id}/summary-sharing/form"
    if share_workspace_id is not None:
        action += f"?workspace_id={share_workspace_id}"
    return _page_shell(
        t("Поделиться встречей", "Share meeting"), embedded=False, csrf_token=csrf_token,
        content_template="cabinet/pages/summary_sharing_form_content.html",
        meeting_id=meeting_id, template_key=template_key, form_action=action,
        link=link, batch=batch, error=error, idempotency_key=idempotency_key or str(uuid4()),
    )


def render_shared_meeting_summary_page(
    *,
    meeting_title: str,
    occurred_at: datetime | None,
    duration_seconds: int,
    summary_sections: list[dict[str, object]],
    protocol: dict | None = None,
    generator_version: str | None = None,
    time_is_upload: bool = False,
    authenticated: bool = False,
    embedded: bool = False,
    save_email_hint: str | None = None,
    pending_shared_count: int = 0,
    referral_signup_url: str | None = None,
    email_mismatch: bool = False,
    current_email: str | None = None,
    link_email_href: str | None = None,
    switch_account_href: str | None = None,
    csrf_token: str | None = None,
    current_share_path: str | None = None,
    share_token: str | None = None,
    share_workspace_id: str | None = None,
    can_save_to_shared_with_me: bool = False,
) -> str:
    request_access_action = (
        f"/api/v1/cabinet/share-invitations/{share_token}/request-access?workspace_id={share_workspace_id}"
        if share_token and share_workspace_id
        else None
    )
    save_summary_action = (
        f"/api/v1/cabinet/share-invitations/{share_token}/save-summary?workspace_id={share_workspace_id}"
        if can_save_to_shared_with_me and share_token and share_workspace_id
        else None
    )
    return _page_shell(
        t("Итоги встречи", "AI Notes"),
        embedded=embedded,
        csrf_token=csrf_token,
        page_template="cabinet/pages/shell.html" if authenticated else "cabinet/pages/public_summary_shell.html",
        content_template="cabinet/pages/shared_meeting_summary_content.html",
        meeting_title=meeting_title,
        occurred_at=occurred_at,
        time_is_upload=time_is_upload,
        duration_seconds=duration_seconds,
        summary_sections=_localized_shared_summary_sections(summary_sections),
        protocol=protocol,
        protocol_about=generator_version == PROTOCOL_ABOUT_GENERATOR_VERSION,
        protocol_html=_render_full_protocol(
            protocol, source_destination_available=False, base_heading_level=2
        ) if protocol else None,
        authenticated=authenticated,
        meeting_list_href=_base_path(embedded),
        save_email_hint=save_email_hint,
        pending_shared_count=pending_shared_count,
        referral_signup_url=referral_signup_url,
        email_mismatch=email_mismatch,
        current_email=current_email,
        link_email_href=link_email_href,
        switch_account_href=switch_account_href,
        current_share_path=current_share_path,
        request_access_action=request_access_action,
        save_summary_action=save_summary_action,
    )


SUMMARY_SECTION_LABELS = {
    "summary": "Кратко",
    "action_items": "Действия",
    "decisions": "Решения",
    "key_points": "Ключевые пункты",
    "followups": "Следующие шаги",
    "risks": "Риски",
    "questions": "Вопросы",
    "evidence": "Подтверждения",
}

SUMMARY_SECTION_LABELS_EN = {
    "summary": "Summary",
    "action_items": "Action Items",
    "decisions": "Decisions",
    "key_points": "Key points",
    "followups": "Follow-ups",
    "risks": "Risks",
    "questions": "Questions",
    "evidence": "Evidence",
}


def _summary_section_labels() -> dict[str, str]:
    return SUMMARY_SECTION_LABELS_EN if current_ui_lang() == "en" else SUMMARY_SECTION_LABELS


def _localized_shared_summary_sections(
    rows: list[dict[str, object]],
) -> list[dict[str, object]]:
    labels = _summary_section_labels()
    grouped: dict[str, list[dict[str, str]]] = {key: [] for key in labels}
    for row in rows[:100]:
        category = str(row.get("category") or "")
        text = str(row.get("text") or "").strip()
        if category not in grouped or not text:
            continue
        grouped[category].append(
            {
                "text": text,
                "sources": row.get("sources", []),
                "owner_text": str(row.get("owner_text") or "").strip(),
                "due_date_text": str(row.get("due_date_text") or "").strip(),
            }
        )
    return [
        {"label": label, "items": grouped[category]}
        for category, label in labels.items()
        if grouped[category]
    ]


def render_settings_page(
    *,
    embedded: bool = False,
    csrf_token: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    profile=None,
    category: str = "account",
    provider_link_options: tuple[cabinet_view_models.ProviderLinkStartOption, ...] = (),
    workspace_spaces: tuple[WorkspaceAccessView, ...] = (),
    workspace_join_offers: tuple[WorkspaceJoinOfferView, ...] = (),
    workspace_offer_result: str | None = None,
    workspace_switch_result: str | None = None,
    account_surface: cabinet_view_models.AccountSettingsSurface | None = None,
    provider_link_result: str | None = None,
    device_revoke_result: str | None = None,
    session_result: str | None = None,
    session_confirmation: dict[str, str] | None = None,
    notification_result: str | None = None,
    account_close_result: str | None = None,
    profile_result: str | None = None,
    preferences_result: str | None = None,
    provider_unlink_result: str | None = None,
    notification_preferences: object | None = None,
    billing_return_path: str | None = None,
) -> str:
    billing_return_path = safe_billing_return_path(billing_return_path)
    account_path = "/desktop/settings/account" if embedded else "/settings/account"
    billing_query = "?" + urlencode({"next": billing_return_path}) if billing_return_path else ""
    offer_result_copy = {
        "accepted": t(
            "Рабочее пространство добавлено. Текущее пространство не изменилось.",
            "Workspace added. Your active workspace has not changed.",
        ),
        "rejected": t(
            "Приглашение отклонено. Текущее пространство не изменилось.",
            "Invitation declined. Your active workspace has not changed.",
        ),
        "unavailable": t(
            "Приглашение больше недоступно. Текущее пространство не изменилось.",
            "Invitation is no longer available. Your active workspace has not changed.",
        ),
    }.get(workspace_offer_result)
    switch_result_copy = {
        "activated": t(
            "Текущее пространство изменено. Новые встречи сохранятся здесь.",
            "Active workspace changed. New meetings will be saved here.",
        ),
    }.get(workspace_switch_result)
    provider_link_outcome = _provider_link_outcome(provider_link_result)
    provider_unlink_outcome = _provider_unlink_outcome(provider_unlink_result)
    requires_account_reauth = "reauth_required" in (
        provider_link_result,
        provider_unlink_result,
        device_revoke_result,
        session_result,
        account_close_result,
    )
    if provider_link_result == "reauth_required":
        provider_link_outcome = {**provider_link_outcome, "kind": "warning"}
    if provider_unlink_result == "reauth_required":
        provider_unlink_outcome = {**provider_unlink_outcome, "kind": "warning"}
    device_revoke_result_copy = {
        "revoked": t(
            "Устройство отозвано. Его активные сессии больше не действуют.",
            "Device revoked. Its active sessions are no longer valid.",
        ),
        "others_revoked": t(
            "Доступ на остальных устройствах завершен. Текущее устройство остается активным.",
            "Access on other devices has been revoked. This device remains active.",
        ),
        "reauth_required": t(
            "Для этого действия войдите через подтвержденную веб-сессию и повторите попытку.",
            "Sign in through a verified web session and try again.",
        ),
        "failed": t(
            "Не удалось отозвать устройство. Попробуйте еще раз.",
            "Could not revoke this device. Please try again.",
        ),
    }.get(device_revoke_result)
    other_account_result = " ".join(
        message
        for message in (
            device_revoke_result_copy,
            {
                "revoked": t(
                    "В том приложении или браузере потребуется войти снова. Здесь вы остались в аккаунте.",
                    "That app or browser will need to sign in again. You remain signed in here.",
                ),
                "failed": t(
                    "Не удалось завершить вход. Попробуйте еще раз.",
                    "Could not end this session. Please try again.",
                ),
                "others_revoked": t(
                    "Другие входы в этом рабочем пространстве завершены. Здесь вы остались в аккаунте.",
                    "Other sessions in this workspace have been signed out. You remain signed in here.",
                ),
                "reauth_required": t(
                    "Чтобы управлять входами, войдите в GRAF снова и повторите попытку.",
                    "Sign in to GRAF again to manage sessions.",
                ),
            }.get(session_result),
            {
                "scheduled": t(
                    "Закрытие аккаунта запланировано. До даты отмены доступ и данные сохраняются, будущие списания отключены.",
                    "Account closure scheduled. Access and data remain available until the scheduled date, and future renewals are turned off.",
                ),
                "canceled": t("Закрытие аккаунта отменено.", "Account closure canceled."),
                "reauth_required": t(
                    "Для закрытия аккаунта войдите через подтвержденную веб-сессию и повторите попытку.",
                    "Sign in through a verified web session to close your account.",
                ),
            }.get(account_close_result),
        )
        if message
    )
    other_account_kind = (
        "error"
        if "failed" in (device_revoke_result, session_result)
        else "warning"
        if "reauth_required" in (device_revoke_result, session_result, account_close_result)
        else "success"
    )
    account_outcomes = (
        provider_link_outcome,
        provider_unlink_outcome,
        (
            {
                "title": {
                    "error": t("Не удалось изменить настройки", "Could not update settings"),
                    "warning": t("Нужно войти снова", "Sign in again"),
                    "success": t("Настройки обновлены", "Settings updated"),
                }[other_account_kind],
                "detail": other_account_result,
                "kind": other_account_kind,
            }
            if other_account_result
            else None
        ),
    )
    account_outcome = max(
        (outcome for outcome in account_outcomes if outcome),
        key=lambda outcome: {"success": 0, "warning": 1, "error": 2}[outcome["kind"]],
        default=None,
    )
    content_templates = {
        "recording": "cabinet/pages/settings_recording_content.html",
        "summaries": "cabinet/pages/settings_summaries_content.html",
        "workspace": "cabinet/pages/settings_workspace_content.html",
        "account": "cabinet/pages/settings_account_content.html",
        "notifications": "cabinet/pages/settings_notifications_content.html",
    }
    titles = {
        "recording": t("Запись встреч", "Meeting recording"),
        "summaries": t("Итоги", "AI Notes"),
        "workspace": t("Пространства", "Workspaces"),
        "account": t("Аккаунт и безопасность", "Account & security"),
        "notifications": t("Уведомления", "Notifications"),
    }
    resolved_category = category if category in content_templates else "account"
    settings_context = {
        "provider_link_options": provider_link_options,
        "provider_link_start_base_path": "/desktop/settings/provider-links"
        if embedded
        else "/settings/provider-links",
        "workspace_spaces": workspace_spaces,
        "workspace_switch_result": switch_result_copy,
        "workspace_switch_action_base_path": "/desktop/settings/spaces"
        if embedded
        else "/settings/spaces",
        "workspace_switch_available": True,
        "workspace_join_offers": workspace_join_offers,
        "workspace_offer_result": offer_result_copy,
        "workspace_offer_action_base_path": "/desktop/settings/join-offers"
        if embedded
        else "/settings/join-offers",
        "summary_formats": [_format_for_display(item) for item in BUILT_IN_TEMPLATES],
        "session_confirmation": session_confirmation,
        "account_surface": account_surface or cabinet_view_models.AccountSettingsSurface(),
        "account_outcome": account_outcome,
        "account_close_requested": account_close_result == "reauth_required",
        "requires_account_reauth": requires_account_reauth,
        "account_reauth_action": "/logout",
        "account_reauth_next": "/login?" + urlencode({"next": account_path + billing_query}, safe="/"),
        "billing_return_path": billing_return_path,
        "account_email_start_action": account_path + "/email-link/start" + billing_query,
        "notification_result": {
            "saved": t("Настройки уведомлений сохранены.", "Notification settings saved."),
            "conflict": t(
                "Настройки изменились. Ваш выбор сохранен в форме. Загрузите актуальные настройки перед повторным сохранением.",
                "Settings changed elsewhere. Your choices are kept in the form — reload the latest settings before saving again.",
            ),
            "invalid": t(
                "Не удалось сохранить настройки: некорректное значение. Проверьте форму и попробуйте еще раз.",
                "Could not save settings: invalid value. Check the form and try again.",
            ),
        }.get(
            notification_result
        ),
        "profile_result": {"saved": t("Профиль сохранен.", "Profile saved.")}.get(profile_result),
        "preferences_result": {
            "saved": t(
                "Настройки языка, часового пояса и темы сохранены.",
                "Language, time zone, and theme settings saved.",
            )
        }.get(
            preferences_result
        ),
        "notification_preferences": notification_preferences or NotificationPreferences(),
    }
    return _page_shell(
        titles[resolved_category],
        embedded=embedded,
        active_nav="settings",
        settings_active=resolved_category,
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        profile=profile,
        content_template=content_templates[resolved_category],
        **settings_context,
    )


def render_provider_link_settings_page(
    surface: cabinet_view_models.ProviderLinkSettingsSurface,
    *,
    embedded: bool = False,
    csrf_token: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    profile=None,
    result: str | None = None,
) -> str:
    base_path = "/desktop/settings/provider-links" if embedded else "/settings/provider-links"
    return _page_shell(
        t("Способ входа", "Sign-in method"),
        embedded=embedded,
        active_nav="settings",
        settings_active="account",
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        profile=profile,
        content_template="cabinet/fragments/provider_link_settings.html",
        surface=surface,
        settings_href="/desktop/settings/account" if embedded else "/settings/account",
        confirmation_action=f"{base_path}/{surface.link_state_id}/confirm",
        restart_action=(
            f"{'/desktop' if embedded else ''}/settings/provider-links/{surface.provider}/start"
            if surface.can_restart and surface.provider in {"yandex", "vk"}
            else None
        ),
        outcome=_provider_link_outcome(result),
    )


def render_account_merge_page(
    preview: MergePreview | None,
    *,
    intent_id: UUID,
    embedded: bool = False,
    csrf_token: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    profile=None,
    error_message: str | None = None,
    blockers: tuple[object, ...] = (),
    requires_reauth: bool = False,
    requires_restart: bool = False,
    provider_id: str | None = None,
    billing_return_path: str | None = None,
) -> str:
    base_path = "/desktop/settings/account/merge" if embedded else "/settings/account/merge"
    settings_path = "/desktop/settings/account" if embedded else "/settings/account"
    billing_return_path = safe_billing_return_path(billing_return_path)
    billing_query = "?" + urlencode({"next": billing_return_path}) if billing_return_path else ""
    provider_label = account_merge_provider_label(provider_id)
    provider_sentence_label = {
        "Email": "Email",
        "способ входа": "Этот способ входа",
        "sign-in method": "This sign-in method",
    }.get(provider_label, provider_label)
    restart_provider = provider_id if provider_id in {"yandex", "vk"} else None
    restart_requires_email = provider_id in {"email", "email_link", "email_magic_link"}
    return _page_shell(
        t(
            "Подключить {provider} к текущему профилю",
            "Connect {provider} to your current account",
            provider=provider_label,
        ),
        embedded=embedded,
        active_nav="settings",
        settings_active="account",
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        profile=profile,
        content_template="cabinet/pages/account_merge_content.html",
        presentation=account_merge_presentation(preview),
        intent_id=intent_id,
        confirm_action=f"{base_path}/{intent_id}/confirm{billing_query}",
        cancel_action=f"{base_path}/{intent_id}/cancel{billing_query}",
        settings_href=settings_path + billing_query,
        billing_return_path=billing_return_path,
        provider_label=provider_label,
        provider_sentence_label=provider_sentence_label,
        connect_action_label=t("Подключить {provider}", "Connect {provider}", provider=provider_label),
        restart_action=(
            f"{'/desktop' if embedded else ''}/settings/provider-links/{restart_provider}/start"
            if restart_provider is not None
            else f"{settings_path}/email-link/start{billing_query}"
            if restart_requires_email
            else None
        ),
        restart_label=(
            t("Получить новый код", "Get a new code")
            if restart_requires_email
            else t("Подключить {provider} заново", "Connect {provider} again", provider=provider_label)
        ),
        restart_requires_email=restart_requires_email,
        reauth_action="/logout",
        reauth_next="/login?" + urlencode({"next": settings_path + billing_query}, safe="/"),
        requires_reauth=requires_reauth,
        requires_restart=requires_restart,
        error_message=error_message,
        blockers=blockers,
    )


def render_meeting_list_fragment(
    response: MeetingListResponse,
    *,
    embedded: bool = False,
    poll_url: str | None = None,
    limit: int = MEETING_LIST_PAGE_SIZE,
    poll_step: int = 0,
) -> str:
    return _render_meeting_list_region(
        response, embedded=embedded, poll_url=poll_url, limit=limit, poll_step=poll_step
    )


def render_calendar_settings_page(
    surface: cabinet_view_models.CalendarSettingsSurfaceView,
    *,
    embedded: bool = False,
    csrf_token: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    profile=None,
) -> str:
    return _page_shell(
        surface.title,
        embedded=embedded,
        active_nav="settings",
        settings_active="calendar",
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        profile=profile,
        content_template="cabinet/fragments/calendar_settings.html",
        skip_target="calendar-settings-region",
        base_path="/desktop/settings/integrations/calendar"
        if embedded
        else "/settings/integrations/calendar",
        surface=surface,
    )


def render_calendar_settings_fragment(
    surface: cabinet_view_models.CalendarSettingsSurfaceView,
    *,
    embedded: bool = False,
    csrf_token: str | None = None,
) -> str:
    return render_template(
        "cabinet/fragments/calendar_settings.html",
        surface=surface,
        embedded=embedded,
        settings_navigation=cabinet_view_models.settings_category_navigation(
            embedded=embedded,
            active="calendar",
        ),
        base_path="/desktop/settings/integrations/calendar"
        if embedded
        else "/settings/integrations/calendar",
        csrf_token=csrf_token,
    )


def calendar_settings_notice_codes(
    *,
    connect_result: str | None = None,
    policy_limited: str | None = None,
    selection_result: str | None = None,
    preferences_result: str | None = None,
    sync_result: str | None = None,
    disconnect_result: str | None = None,
) -> tuple[str, ...]:
    codes: list[str] = []
    result_map = {
        "success": "connect_success",
        "cancelled": "connect_cancelled",
        "invalid_credentials": "connect_invalid_credentials",
        "denied": "connect_denied",
        "failed": "connect_failed",
        "no_readable_calendars": "no_readable_calendars",
        "dependency_missing": "dependency_missing",
    }
    if connect_result:
        code = result_map.get(connect_result.strip().lower())
        if code:
            codes.append(code)
    if policy_limited:
        normalized = policy_limited.strip().lower()
        if normalized in {"admin_required", "workspace_policy", "tenant_policy"}:
            codes.append("policy_limited")
        elif normalized in {"provider_limited", "unsupported_provider"}:
            codes.append("provider_limited")
    if selection_result:
        normalized_selection = selection_result.strip().lower()
        if normalized_selection == "saved":
            codes.append("selection_saved")
        elif normalized_selection == "empty":
            codes.append("selection_empty")
        elif normalized_selection == "limit_exceeded":
            codes.append("selection_limit")
    if preferences_result and preferences_result.strip().lower() == "saved":
        codes.append("preferences_saved")
    if sync_result:
        normalized_sync = sync_result.strip().lower()
        sync_codes = {
            "catalog_updated": "sync_catalog_updated",
            "completed": "sync_completed",
            "accepted": "sync_accepted",
            "already_running": "sync_already_running",
            "reconnect_required": "sync_reconnect_required",
            "unavailable": "sync_unavailable",
            "failed": "sync_failed",
        }
        code = sync_codes.get(normalized_sync)
        if code:
            codes.append(code)
    if disconnect_result:
        normalized_disconnect = disconnect_result.strip().lower()
        disconnect_codes = {
            "success": "disconnect_success",
            "partial": "disconnect_partial",
            "failed": "disconnect_failed",
        }
        code = disconnect_codes.get(normalized_disconnect)
        if code:
            codes.append(code)
    return tuple(codes)


def calendar_connection_result_from_problem(code: str | None) -> str:
    result_map = {
        "unsupported_calendar_provider": "failed",
        "credential_encryption_key_unavailable": "failed",
        "calendar_credential_key_unavailable": "failed",
        "invalid_credentials": "invalid_credentials",
        "tenant_policy_denied": "denied",
        "provider_timeout": "failed",
        "provider_unavailable": "failed",
        "invalid_payload": "failed",
        "provider_policy_denied": "denied",
        "rate_limited": "failed",
        "calendar_catalog_empty": "no_readable_calendars",
        "no_readable_calendars": "no_readable_calendars",
    }
    return result_map.get(code or "", "failed")


def _meeting_list_more_url(*, embedded: bool, poll_url: str | None, next_limit: int) -> str:
    """URL того же списка (с поиском и фильтрами), но с большим лимитом."""
    base = _base_path(embedded)
    query_items: list[tuple[str, str]] = []
    if poll_url:
        parts = urlsplit(poll_url)
        query_items = [
            (key, value)
            for key, value in parse_qs(parts.query, keep_blank_values=True).items()
            for value in value
            if key not in {"limit", "poll"} and value != ""
        ]
    query_items.append(("limit", str(next_limit)))
    return f"{base}?{urlencode(query_items)}#meeting-list-first-new"


def _render_meeting_list_more(
    response: MeetingListResponse,
    *,
    embedded: bool,
    poll_url: str | None,
    limit: int,
) -> str:
    """Хвост списка: ссылка «Показать еще» (скрипт нажимает её сам при прокрутке до конца)."""
    if not response._has_more:
        return ""
    if limit >= MEETING_LIST_MAX_LIMIT:
        return (
            '<p class="meeting-list-more muted" data-meeting-list-more>'
            + escape(
                t(
                    "Показаны не все встречи. Уточните поиск или фильтры, чтобы найти остальные.",
                    "Not all meetings are shown. Refine your search or filters to find the rest.",
                )
            )
            + "</p>"
        )
    next_limit = min(max(limit, MEETING_LIST_PAGE_SIZE) + MEETING_LIST_PAGE_SIZE, MEETING_LIST_MAX_LIMIT)
    href = escape(_meeting_list_more_url(embedded=embedded, poll_url=poll_url, next_limit=next_limit))
    # Скрипт подгружает следующую порцию сам, когда конец списка виден; ссылка нужна без скрипта.
    return (
        '<p class="meeting-list-more" data-meeting-list-more>'
        '<span class="meeting-list-more__skeleton" aria-hidden="true"><span></span><span></span><span></span></span>'
        f'<a class="button" data-meeting-list-more-link href="{href}">{escape(t("Показать еще", "Show more"))}</a></p>'
    )


def _mark_first_new_meeting_row(rows: list[str], *, limit: int) -> list[str]:
    """Помечает первую встречу из новой порции, чтобы после «Показать ещё» пролистать к ней."""
    previous_limit = limit - MEETING_LIST_PAGE_SIZE
    if previous_limit <= 0 or previous_limit >= len(rows):
        return rows
    marked = list(rows)
    marked[previous_limit] = marked[previous_limit].replace(
        '<li class="meeting-row', '<li id="meeting-list-first-new" class="meeting-row', 1
    )
    return marked


def _render_meeting_list_empty(*, embedded: bool) -> str:
    upload_button = (
        '<button class="button primary" type="button" data-manual-upload-open>'
        f'{render_icon("upload")}<span>{escape(t("Загрузить запись", "Upload recording"))}</span></button>'
    )
    if embedded:
        copy = escape(
            t(
                "Начните запись в приложении, посмотрите пример итогов или загрузите готовую запись.",
                "Start recording in the app, view sample AI Notes, or upload an existing recording.",
            )
        )
        actions = (
            '<button class="button primary" type="button" data-onboarding-start-recording>'
            f'<span>{escape(t("Начать запись", "Start recording"))}</span></button>'
            '<button class="button" type="button" data-manual-upload-open>'
            f'{render_icon("upload")}<span>{escape(t("Загрузить запись", "Upload recording"))}</span></button>'
            f'<a class="button quiet" href="/desktop/meetings/demo">{escape(t("Открыть пример", "Open example"))}</a>'
        )
    else:
        copy = escape(
            t(
                "Загрузите готовую запись. Или откройте пример итогов.",
                "Upload an existing recording or open sample AI Notes.",
            )
        )
        actions = (
            upload_button
            + f'<a class="button" href="/download">{escape(t("Скачать приложение", "Download app"))}</a>'
            + f'<a class="button quiet" href="/meetings/demo">{escape(t("Открыть пример", "Open example"))}</a>'
        )
    return (
        f'<div class="empty-state"><strong>{escape(t("Пока нет встреч", "No meetings yet"))}</strong>'
        f"<span>{copy}</span>"
        f'<span class="empty-state__actions">{actions}</span></div>'
    )


def _render_meeting_list_region(
    response: MeetingListResponse,
    *,
    embedded: bool,
    csrf_token: str | None = None,
    poll_url: str | None = None,
    limit: int = MEETING_LIST_PAGE_SIZE,
    poll_step: int = 0,
) -> str:
    query_value = " ".join((response.filters.q or "").split())
    has_refinement = bool(query_value or response.filters.status or response.filters.access)
    sort_value = cabinet_view_models.normalize_meeting_list_sort(response.filters.sort)
    time_basis: cabinet_view_models.MeetingListTimeBasis = (
        "updated" if sort_value in {"updated_desc", "updated_asc"} else "meeting"
    )
    row_markup = _mark_first_new_meeting_row(
        [
            _render_meeting_row(
                item,
                embedded=embedded,
                csrf_token=csrf_token,
                time_basis=time_basis,
            )
            for item in response.items
        ],
        limit=limit,
    )
    rows = "\n".join(row_markup)
    meetings_aria = escape(t("Встречи", "Meetings"))
    if rows:
        list_content = f'<ol class="meeting-list" role="list" aria-label="{meetings_aria}">{rows}</ol>'
    else:
        if has_refinement:
            reset_href = "/desktop/meetings" if embedded else "/meetings"
            list_content = (
                f'<div class="empty-state"><strong>{escape(t("Ничего не найдено", "No meetings found"))}</strong>'
                f'<span>{escape(t("Измените запрос или сбросьте фильтры.", "Try a different query or reset filters."))}</span>'
                f'<span class="empty-state__actions"><a class="button quiet" href="{reset_href}" data-filter-reset>{escape(t("Сбросить фильтры", "Reset filters"))}</a></span></div>'
            )
        else:
            list_content = _render_meeting_list_empty(embedded=embedded)
    more_content = _render_meeting_list_more(
        response, embedded=embedded, poll_url=poll_url, limit=limit
    )
    poll_attrs = _meeting_list_poll_attrs(
        response, poll_url=poll_url, poll_empty=embedded, poll_step=poll_step
    )
    result_count_copy = (
        t("Найдено: больше {count}", "Found: more than {count}", count=len(response.items))
        if response._has_more
        else t("Найдено: {count}", "Found: {count}", count=len(response.items))
    )
    result_count = (
        f'<div class="meeting-result-count" data-meeting-result-count>{escape(result_count_copy)}</div>'
        if has_refinement
        else ""
    )
    result_complete = "false" if response._has_more else "true"
    content = f"""
      <div class="list-loading-state" data-list-loading-state role="status" aria-live="polite" hidden>
        <span>{escape(t("Загружаем встречи…", "Loading meetings…"))}</span>
        <div class="list-loading-skeleton" aria-hidden="true">
          <span></span><span></span><span></span>
        </div>
      </div>
      <div data-list-current-content data-meeting-result-complete="{result_complete}">
        {result_count}
        <section class="list-card cabinet-card" aria-label="{meetings_aria}" data-meeting-list{poll_attrs}>
          {list_content}
        </section>
        {more_content}
      </div>
    """
    return render_template(
        "cabinet/fragments/meeting_list.html",
        content=trusted_component_html(content, source="meeting_list.rows"),
    )


def _render_manual_upload_fragment(
    *,
    embedded: bool,
    csrf_token: str | None,
    upload_limits: ManualUploadLimits | None = None,
) -> str:
    base_path = _base_path(embedded)
    limits = upload_limits or ManualUploadLimits()
    limit_parts = []
    if limits.max_bytes:
        limit_parts.append(
            t("размер до {size}", "up to {size}", size=format_decimal_bytes(limits.max_bytes))
        )
    if limits.max_duration_seconds:
        limit_parts.append(
            t(
                "длительность до {duration}",
                "up to {duration}",
                duration=cabinet_view_models.format_duration(limits.max_duration_seconds),
            )
        )
    return render_template(
        "cabinet/fragments/manual_upload.html",
        embedded=embedded,
        upload_available=bool(csrf_token),
        upload_endpoint="/api/v1/cabinet/media-uploads",
        media_accept=MANUAL_MEDIA_UPLOAD_ACCEPT,
        upload_max_bytes=limits.max_bytes,
        upload_max_duration_seconds=limits.max_duration_seconds,
        upload_max_bytes_label=format_decimal_bytes(limits.max_bytes) if limits.max_bytes else "",
        upload_max_duration_label=(
            cabinet_view_models.format_duration(limits.max_duration_seconds)
            if limits.max_duration_seconds
            else ""
        ),
        upload_limits_label=(", ".join(limit_parts)[:1].upper() + ", ".join(limit_parts)[1:]),
        detail_base_path=base_path,
        login_href=f"/login?next={base_path}",
    )


def _without_query_keys(url: str, keys: frozenset[str]) -> str:
    parts = urlsplit(url)
    if not parts.query:
        return url
    kept = [
        (key, value)
        for key, value in parse_qs(parts.query, keep_blank_values=True).items()
        for value in value
        if key not in keys
    ]
    query = urlencode(kept)
    return f"{parts.path}?{query}" if query else parts.path


def _meeting_list_poll_attrs(
    response: MeetingListResponse,
    *,
    poll_url: str | None,
    poll_empty: bool,
    poll_step: int = 0,
) -> str:
    if not poll_url:
        return ""
    if not _meeting_list_should_poll(response, poll_empty=poll_empty):
        return ""
    hx_get = escape(_without_query_keys(poll_url, frozenset({"poll"})))
    interval = meeting_list_poll_interval_seconds(max(0, poll_step))
    return (
        f' data-upload-progress-poll hx-get="{hx_get}" hx-trigger="every {interval}s" '
        f'hx-vals=\'{{"poll": {max(0, poll_step) + 1}}}\' '
        'hx-target="#meeting-list-region" hx-select="#meeting-list-region" hx-swap="outerHTML"'
    )


def _meeting_list_should_poll(response: MeetingListResponse, *, poll_empty: bool) -> bool:
    if not response.items:
        return poll_empty
    for item in response.items:
        presentation_status = cabinet_view_models.meeting_list_presentation_status(item)
        if presentation_status == "failed":
            continue
        if (
            (item.upload is not None and item.upload.is_active)
            or presentation_status == "uploading"
            or item.playback.state == "preparing"
        ):
            return True
    return False


def render_meeting_detail_page(
    review: MeetingReviewResponse,
    *,
    embedded: bool = False,
    csrf_token: str | None = None,
    poll_url: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
    profile=None,
    shared_workspace_id: UUID | None = None,
    title_edit: dict[str, str] | None = None,
    result_view_proofs: Mapping[str, str] | None = None,
    viral_copy_footer_enabled: bool = True,
    viral_referral_url: str = "",
    shared_parallel_meetings: list[dict[str, object]] | None = None,
    first_result_hint_dismissed: bool = False,
) -> str:
    content = _render_meeting_detail_content(
        review,
        embedded=embedded,
        csrf_token=csrf_token,
        poll_url=poll_url,
        shared_workspace_id=shared_workspace_id,
        title_edit=title_edit,
        result_view_proofs=result_view_proofs,
        viral_copy_footer_enabled=viral_copy_footer_enabled,
        viral_referral_url=viral_referral_url,
        shared_parallel_meetings=shared_parallel_meetings,
        first_result_hint_dismissed=first_result_hint_dismissed,
        default_summary_output_language=(
            getattr(profile, "summary_output_language", None) or "auto"
        ),
    )
    return _page_shell(
        review.meeting.title,
        content,
        embedded=embedded,
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        profile=profile,
        content_source="meeting_detail.content",
    )


def render_meeting_detail_fragment(
    review: MeetingReviewResponse,
    *,
    embedded: bool = False,
    csrf_token: str | None = None,
    focus_calendar_context: bool = False,
    poll_url: str | None = None,
    profile=None,
    shared_workspace_id: UUID | None = None,
    result_view_proofs: Mapping[str, str] | None = None,
    viral_copy_footer_enabled: bool = True,
    viral_referral_url: str = "",
    shared_parallel_meetings: list[dict[str, object]] | None = None,
    first_result_hint_dismissed: bool = False,
) -> str:
    return render_template(
        "cabinet/fragments/meeting_detail.html",
        content=trusted_component_html(
            _render_meeting_detail_content(
                review,
                embedded=embedded,
                csrf_token=csrf_token,
                focus_calendar_context=focus_calendar_context,
                poll_url=poll_url,
                shared_workspace_id=shared_workspace_id,
                result_view_proofs=result_view_proofs,
                viral_copy_footer_enabled=viral_copy_footer_enabled,
                viral_referral_url=viral_referral_url,
                shared_parallel_meetings=shared_parallel_meetings,
                first_result_hint_dismissed=first_result_hint_dismissed,
                default_summary_output_language=(
                    getattr(profile, "summary_output_language", None) or "auto"
                ),
            ),
            source="meeting_detail.content",
        ),
    )


def _render_meeting_detail_content(
    review: MeetingReviewResponse,
    *,
    embedded: bool,
    csrf_token: str | None = None,
    focus_calendar_context: bool = False,
    poll_url: str | None = None,
    shared_workspace_id: UUID | None = None,
    title_edit: dict[str, str] | None = None,
    result_view_proofs: Mapping[str, str] | None = None,
    viral_copy_footer_enabled: bool = True,
    viral_referral_url: str = "",
    shared_parallel_meetings: list[dict[str, object]] | None = None,
    first_result_hint_dismissed: bool = False,
    default_summary_output_language: str = "auto",
) -> str:
    transcript_rows = rendered_transcript_rows(review)
    speaker_palette = _speaker_palette(review.speakers)
    attribution_notice = _speaker_attribution_notice(review)
    transcript = trusted_component_html(
        _render_transcript(
            transcript_rows,
            speaker_palette,
            result_view_proofs=result_view_proofs,
            rename_targets=_transcript_rename_targets(
                review, embedded=embedded, shared_workspace_id=shared_workspace_id
            ),
        ),
        source="meeting_detail.transcript",
    )
    if "source_result_id" in parse_qs(urlsplit(poll_url or "").query):
        transcript = trusted_component_html(
            '<div class="muted" role="status">'
            + escape(
                t(
                    "Показана сохраненная редакция расшифровки из ссылки на источник.",
                    "Showing the saved transcript version referenced by this source link.",
                )
            )
            + "</div>"
            + str(transcript), source="meeting_detail.transcript",
        )
    if not review.transcript.available:
        transcript = trusted_component_html(
            f"""
            <div class="empty-state">
              <div>
                <strong>{escape(_empty_title(review))}</strong>
                <div class="muted">{escape(_empty_body(review))}</div>
              </div>
            </div>
            """,
            source="meeting_detail.empty_transcript",
        )
    outcomes_selected = review.notes_action_truth.summary.state == "available" or bool(
        review.access is not None
        and review.access.state == "owner"
        and review.transcript.available
    )
    content_export_available = review.content_exports is not None and (
        (
            review.transcript.available
            and review.content_exports.transcript.state == "available"
        )
        or review.content_exports.summary.state in {"available", "partial"}
        or (
            review.transcript.available
            and review.content_exports.combined.state == "available"
        )
    )
    meeting_details_available = _meeting_details_available(review) and shared_workspace_id is None
    summary_lifecycle = _summary_render_lifecycle(review)
    summary_source_stale = summary_lifecycle["source_state"] == "stale"
    reprocess_available = bool(
        shared_workspace_id is None and review.processing.reprocess_available
    )
    replacement_attempt = bool(
        shared_workspace_id is None
        and review.access is not None
        and review.access.state == "owner"
        and review.processing.attempt_ordinal > 1
        and review.processing.content_available
    )
    replacement_active = bool(
        replacement_attempt
        and review.processing.state not in {"ready", "failed", "blocked"}
    )
    replacement_failed = bool(
        replacement_attempt and review.processing.state in {"failed", "blocked"}
    )
    more_actions_available = (
        content_export_available
        or review.governance.download.state == "available"
        or meeting_details_available
        or review.governance.delete.state == "available"
        or reprocess_available
    )
    current_summary_format_key = review.template.reason or "graf-auto-v1"
    current_summary_format = BUILT_IN_BY_KEY.get(current_summary_format_key)
    shared_api_root = f"/api/v1/cabinet/shared-meetings/{review.meeting.meeting_id}"
    shared_query = f"?workspace_id={shared_workspace_id}" if shared_workspace_id is not None else ""
    playback_path = (
        f"{shared_api_root}/playback{shared_query}"
        if shared_workspace_id is not None
        else review.playback.playback_path
    )
    audio_download_href = (
        f"{shared_api_root}/downloads/audio{shared_query}"
        if shared_workspace_id is not None
        else f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/downloads/audio"
    )
    content_export_endpoint = (
        f"{shared_api_root}/content-exports{shared_query}"
        if shared_workspace_id is not None
        else f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/content-exports"
    )
    return render_template(
        "cabinet/pages/meeting_detail_content.html",
        default_summary_output_language=default_summary_output_language,
        first_result_hint_dismissed=first_result_hint_dismissed,
        is_meeting_owner=bool(
            shared_workspace_id is None
            and review.access is not None
            and review.access.can_share
        ),
        viral_copy_footer_enabled=viral_copy_footer_enabled,
        viral_referral_url=viral_referral_url,
        shared_parallel_meetings=shared_parallel_meetings or [],
        share_media_version=(sha256(f"{review.provenance.media_revision_id or 'absent'}:{next((turn.processing_result_id for turn in review.transcript.speaker_turns if turn.processing_result_id), None) or 'absent'}".encode()).hexdigest()[:24] if shared_workspace_id is not None else ""),
        embedded=embedded,
        base_path=_base_path(embedded),
        meeting_title=review.meeting.title,
        protocol=review.notes_action_truth.protocol,
        protocol_about=(
            review.notes_action_truth.provenance is not None
            and review.notes_action_truth.provenance.generator_version == PROTOCOL_ABOUT_GENERATOR_VERSION
        ),
        title_version=review.meeting.title_version if shared_workspace_id is None else None,
        title_edit=title_edit or {},
        title_csrf_token=csrf_token or "",
        meeting_date=(
            t("Загружено ", "Uploaded ")
            if review.meeting.started_at is None
            and review.meeting.source == "manual_upload"
            and review.meeting.uploaded_at is not None
            else ""
        )
        + user_time_element(
            cabinet_view_models.meeting_time_value(review.meeting, time_basis="meeting")
        ),
        meeting_duration=cabinet_view_models.format_duration(review.meeting.duration_seconds),
        status_label=_ui_text(review.meeting.status_label),
        media_revision_id=(
            ""
            if shared_workspace_id is not None
            else str(review.provenance.media_revision_id or "")
        ),
        local_media_revision_id=(
            ""
            if shared_workspace_id is not None
            else review.provenance.local_media_revision_id or ""
        ),
        playback_poll_url=poll_url or "",
        playback_poll_active="true" if review.playback.state == "preparing" else "false",
        processing_state=review.processing.state,
        processing_workflow_id=review.processing.workflow_id or "",
        processing_attempt_ordinal=review.processing.attempt_ordinal,
        reprocess_available=reprocess_available,
        replacement_attempt=replacement_attempt,
        replacement_active=replacement_active,
        replacement_failed=replacement_failed,
        processing_published_attempt=(
            review.processing.attempt_ordinal
            if replacement_attempt and review.processing.state == "ready"
            else ""
        ),
        processing_reason_code=review.processing.reason_code or "",
        processing_reason_label=_ui_text(review.processing.reason_label or ""),
        transcript_available=review.transcript.available,
        transcript_language_code=(
            review.transcript.language.strip().split("-")[0].upper()
            if review.transcript.available and review.transcript.language
            else ""
        ),
        transcript_degraded_reason=review.transcript.degraded_reason or "",
        stored_outcomes_available=review.notes_action_truth.source_basis == "stored_output",
        summary_rendered_state="available" if review.notes_action_truth.source_basis == "stored_output" else review.notes_action_truth.summary.state,
        playback_live_label=review.playback.label,
        top_actions=trusted_component_html(
            _render_meeting_workspace_actions(
                review,
                embedded=embedded,
                more_actions_available=more_actions_available,
                shared_workspace_id=shared_workspace_id,
            ),
            source="meeting_detail.top_actions",
        ),
        outcomes_selected=outcomes_selected,
        content_export_available=content_export_available,
        no_script_downloads=[
            {
                "label": (
                    t("Скачать расшифровку", "Download transcript")
                    if artifact.artifact_class == "transcript"
                    else t("Скачать итоги", "Download AI Notes")
                ),
                "href": (
                    f"{shared_api_root}/downloads/{artifact.artifact_class}{shared_query}"
                    if shared_workspace_id is not None
                    else f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/downloads/{artifact.artifact_class}"
                ),
            }
            for artifact in review.artifacts
            if artifact.artifact_class in {"transcript", "summary"}
            and artifact.state == "available"
            and artifact.action == "download"
            and not replacement_active
        ],
        meeting_details_available=meeting_details_available,
        more_actions_available=more_actions_available,
        meeting_id=review.meeting.meeting_id,
        summary_lifecycle=summary_lifecycle,
        summary_source_stale=summary_source_stale,
        summary_section_labels=_summary_section_labels(),
        summary_controls_available=bool(
            review.access is not None
            and review.access.state == "owner"
            and review.transcript.available
        ),
        summary_formats=[_format_for_display(item) for item in BUILT_IN_TEMPLATES],
        current_summary_format_key=current_summary_format_key,
        current_summary_format_version=str(
            review.template.template_version
            or (current_summary_format.version if current_summary_format is not None else "")
        ),
        current_summary_format_id=str(review.template.template_id or ""),
        current_summary_format=(
            localized_template_name(current_summary_format)
            if current_summary_format is not None
            else (t("Авто", "Auto") if review.template.label == "Template" else review.template.label)
        ),
        current_outcome_set_id=(
            str(review.template.outcome_set_id or "")
            if review.template.outcome_set_id is not None
            else ""
        ),
        current_summary_format_template_id=(str(review.template.template_id or "")),
        summary_settings_href=_settings_path(embedded) + "#summary-formats",
        audio_download_available=(review.governance.download.state == "available"),
        export_dialog_available=review.content_exports is not None,
        audio_download_href=audio_download_href,
        outcomes=trusted_component_html(
            _render_notes_outcomes(review, result_view_proofs=result_view_proofs),
            source="meeting_detail.outcomes",
        ),
        transcript=transcript,
        calendar_context_chooser=trusted_component_html(
            _render_calendar_context_chooser(
                review,
                embedded=embedded,
                csrf_token=csrf_token,
            ),
            source="meeting_detail.calendar_context_chooser",
        ),
        revision_status=trusted_component_html(
            _render_revision_status(review), source="meeting_detail.revision_status"
        ),
        calendar_context=trusted_component_html(
            _render_calendar_context(
                review,
                embedded=embedded,
                csrf_token=csrf_token,
                focus_heading=focus_calendar_context,
            ),
            source="meeting_detail.calendar_context",
        ),
        speaker_attribution_notice_title=(attribution_notice[0] if attribution_notice else ""),
        speaker_attribution_notice_body=(attribution_notice[1] if attribution_notice else ""),
        artifacts=trusted_component_html(
            _render_artifacts(review), source="meeting_detail.artifacts"
        ),
        deletion_truth_copy=review.deletion_truth_copy or "",
        deletion_truth_text=_ui_text(review.deletion_truth_copy or ""),
        delete_confirmation=trusted_component_html(
            _render_delete_confirmation(
                review,
                embedded=embedded,
                csrf_token=csrf_token,
            ),
            source="meeting_detail.delete_confirmation",
        ),
        delete_action=trusted_component_html(
            _render_delete_action(review),
            source="meeting_detail.delete_confirmation",
        ),
        deletion_report_href=(
            f"{_base_path(embedded)}/{review.meeting.meeting_id}/deletion-report"
            if review.governance.delete.state == "available"
            else ""
        ),
        speaker_lanes=trusted_component_html(
            _render_speaker_lanes(review, embedded=embedded, csrf_token=csrf_token, shared_workspace_id=shared_workspace_id),
            source="meeting_detail.speaker_lanes",
        ),
        activity=trusted_component_html(_render_activity(review), source="meeting_detail.activity"),
        playback=trusted_component_html(
            _render_playback(
                review,
                embedded=embedded,
                csrf_token=csrf_token,
                playback_path=playback_path,
                shared_workspace_id=shared_workspace_id,
            ),
            source="meeting_detail.playback",
        ),
        content_export_dialog=trusted_component_html(
            _render_content_export_dialog(
                review,
                csrf_token=csrf_token,
                embedded=embedded,
                endpoint=content_export_endpoint,
                audio_download_href=(
                    audio_download_href
                    if review.governance.download.state == "available"
                    else None
                ),
            ),
            source="meeting_detail.content_export_dialog",
        ),
    )


def _meeting_details_available(review: MeetingReviewResponse) -> bool:
    return bool(
        review.artifacts
        or (review.activity is not None and review.activity.items)
        or (review.speakers is not None and review.speakers.speakers)
        or review.provenance.media_revision_id
        or review.provenance.local_media_revision_id
        or review.calendar_context
        or review.deletion_truth_copy
    )


def _summary_render_lifecycle(review: MeetingReviewResponse) -> dict[str, str]:
    """Project independent summary dimensions for the server-rendered detail."""
    summary = review.notes_action_truth.summary
    result_state = (
        "ready"
        if review.notes_action_truth.source_basis == "stored_output"
        and summary.state in {"available", "not_found", "not_inferable"}
        else "absent"
    )
    export_summary = review.content_exports.summary if review.content_exports else None
    summary_reason = export_summary.reason if export_summary is not None else None

    if summary_reason == "stored_summary_revision_stale":
        source_state = "stale"
        reason_code = "stored_summary_revision_stale"
    elif review.processing.state in {"failed", "blocked"} and not review.transcript.available:
        source_state = "transcript_failed"
        reason_code = "transcript_failed"
    elif review.processing.state in {"processing", "submitted", "uploading"}:
        source_state = "not_ready"
        reason_code = "transcript_not_ready"
    elif not review.transcript.available and review.processing.state in {"ready", "partial"}:
        source_state = "empty"
        reason_code = "source_empty"
    else:
        source_state = "current"
        reason_code = ""

    generation_state = "idle"
    if summary.state == "processing":
        generation_state = "updating" if result_state == "ready" else "preparing"
    elif summary.state == "blocked":
        generation_state = "blocked"
    elif summary.state == "deferred":
        generation_state = "deferred"
    elif summary.state == "unsafe":
        generation_state = "ambiguous"
    elif summary.state in {"not_found", "not_inferable"}:
        generation_state = "no_supported_content"

    template_key = review.template.reason or ""
    if review.template.state != "available":
        availability_state = "unavailable"
    elif template_key and template_key not in BUILT_IN_BY_KEY and review.template.template_id is None:
        availability_state = "retired"
    else:
        availability_state = "available"
    if not reason_code:
        if availability_state == "retired":
            reason_code = "summary_type_retired"
        elif availability_state != "available":
            reason_code = "summary_type_unavailable"
        elif generation_state != "idle":
            reason_code = f"summary_{generation_state}"
        elif summary.state == "unavailable":
            reason_code = "summary_unavailable"

    return {
        "result_state": result_state,
        "generation_state": generation_state,
        "source_state": source_state,
        "availability_state": availability_state,
        "reason_code": reason_code[:80],
    }


def _render_meeting_workspace_actions(
    review: MeetingReviewResponse,
    *,
    embedded: bool,
    more_actions_available: bool,
    shared_workspace_id: UUID | None = None,
) -> str:
    share_available = review.governance.share.state == "available"
    share_attributes = (
        ' aria-haspopup="dialog" aria-expanded="false"'
        if share_available
        else ' disabled aria-disabled="true" aria-describedby="meeting-share-disabled-reason"'
    )
    share_reason = (
        ""
        if share_available
        else '<span class="sr-only" id="meeting-share-disabled-reason">'
        + escape(t("Поделиться пока недоступно по политике встречи", "Sharing is currently unavailable under meeting policy"))
        + "</span>"
    )
    share_url = f"{_base_path(embedded)}/{review.meeting.meeting_id}/share"
    if shared_workspace_id is not None:
        share_url += f"?workspace_id={shared_workspace_id}"
    form_url = f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/summary-sharing/form"
    form_query = {"template_key": review.template.reason or "graf-auto-v1"}
    if shared_workspace_id is not None:
        form_query["workspace_id"] = str(shared_workspace_id)
    form_url += "?" + urlencode(form_query)
    form_link = (
        f'<noscript><a href="{escape(form_url)}">{escape(t("Поделиться встречей", "Share meeting"))}</a></noscript>'
        if share_available
        else ""
    )
    share_state = review.share
    access_state = (review.access or review.meeting.access).state
    is_shared = (
        access_state in {"team", "shared"}
        or (
            share_state is not None
            and (
                share_state.team_visibility != "disabled"
                or bool(share_state.active_grants)
                or bool(share_state.active_invitations)
                or share_state.public_link_state == "enabled"
            )
        )
    )
    share_tone = "shared" if is_shared else "private"
    share_icon = render_icon("globe" if is_shared else "lock")
    quick_link_path = (
        f"/shared-meetings/{review.meeting.meeting_id}?workspace_id={shared_workspace_id}"
        if shared_workspace_id is not None
        else f"/meetings/{review.meeting.meeting_id}"
    )
    quick_link_disabled = "" if share_available else ' disabled aria-disabled="true"'
    more_label = escape(t("Еще", "More"))
    more_action = ""
    if more_actions_available:
        more_action = f"""
      <button type="button" id="meeting-actions-trigger" class="icon-button" data-meeting-panel-open="more"
              aria-haspopup="menu" aria-controls="meeting-context-more"
              aria-expanded="false" aria-label="{more_label}" title="{more_label}">{render_icon("more-vertical")}</button>
        """
    return f"""
      <div class="detail-share-split" data-share-state="{share_tone}">
        <button type="button" class="detail-share-button" data-share-dialog-open aria-controls="meeting-share-dialog" hx-get="{share_url}" hx-target="#meeting-share-host" hx-swap="innerHTML"{share_attributes}>{share_icon}<span>{escape(t("Поделиться", "Share"))}</span></button>
        <button type="button" class="detail-share-quick-link" data-detail-quick-link data-quick-link-path="{escape(quick_link_path)}" aria-label="{escape(t("Скопировать ссылку на встречу", "Copy meeting link"))}" title="{escape(t("Скопировать ссылку", "Copy link"))}"{quick_link_disabled}><span data-quick-link-icon>{render_icon("link")}</span><span data-quick-link-check hidden>{render_icon("check")}</span></button>
      </div>
      <span class="sr-only" data-detail-quick-link-status role="status" aria-live="polite"></span>
      {share_reason}
      {form_link}
      {more_action}
    """


def _render_content_export_dialog(
    review: MeetingReviewResponse,
    *,
    csrf_token: str | None,
    embedded: bool,
    endpoint: str | None = None,
    audio_download_href: str | None = None,
) -> str:
    capability = review.content_exports
    if capability is None:
        return ""
    hidden_transcript = capability.transcript.model_copy(
        update={
            "state": "missing",
            "reason": "Transcript remains hidden until same-attempt diarization is confirmed.",
        }
    )
    hidden_combined = capability.combined.model_copy(
        update={
            "state": "missing",
            "reason": "Combined export requires a visible transcript.",
        }
    )
    scope_states = {
        "transcript": capability.transcript if review.transcript.available else hidden_transcript,
        "summary": capability.summary,
        "combined": capability.combined if review.transcript.available else hidden_combined,
    }
    scope_labels = {
        "transcript": t("Расшифровка", "Transcript"),
        "summary": t("Итоги", "AI Notes"),
        "combined": t("Расшифровка и итоги", "Transcript & AI Notes"),
    }
    state_labels = {
        "available": t("доступно", "available"),
        "partial": t("частично готово", "partially ready"),
        "processing": t("обрабатывается", "processing"),
        "missing": t("недоступно", "unavailable"),
        "denied": t("запрещено политикой", "disabled by policy"),
        "deletion_in_progress": t("встреча удаляется", "meeting is being deleted"),
        "failed": t("ошибка подготовки", "preparation failed"),
        "audit_unavailable": t("аудит недоступен", "audit unavailable"),
    }
    initial_scope = next(
        (
            scope
            for scope, state in scope_states.items()
            if state.state == "available" or (scope == "summary" and state.state == "partial")
        ),
        "transcript",
    )
    scope_options = "".join(
        (
            f'<option value="{scope}" '
            f"{'selected' if scope == initial_scope else ''} "
            f"{'disabled' if not (state.state == 'available' or (scope == 'summary' and state.state == 'partial')) else ''}>"
            f"{escape(scope_labels[scope])}"
            f"{'' if state.state == 'available' else f' — {escape(state_labels[state.state])}'}</option>"
        )
        for scope, state in scope_states.items()
    )
    format_data = " ".join(
        f'data-export-formats-{scope}="{escape(",".join(formats))}"'
        for scope, formats in capability.formats.items()
    )
    format_groups = (
        (t("Текст", "Text"), ("txt", "md")),
        (t("Таблицы", "Spreadsheets"), ("csv", "xlsx")),
        (t("Данные", "Data"), ("json",)),
        (t("Субтитры", "Subtitles"), ("srt", "vtt")),
    )
    format_labels = {
        "txt": t("Текст (.txt)", "Plain text (.txt)"),
        "md": "Markdown (.md)",
        "csv": t("Таблица CSV (.csv)", "CSV spreadsheet (.csv)"),
        "xlsx": "Excel (.xlsx)",
        "json": "JSON (.json)",
        "srt": t("Субтитры (.srt)", "Subtitles (.srt)"),
        "vtt": "WebVTT (.vtt)",
    }
    initial_formats = set(capability.formats[initial_scope])
    format_options = "".join(
        f'<optgroup label="{escape(group_label)}">'
        + "".join(
            f'<option value="{format_name}">{escape(format_labels[format_name])}</option>'
            for format_name in group_formats
            if format_name in initial_formats
        )
        + "</optgroup>"
        for group_label, group_formats in format_groups
        if any(format_name in initial_formats for format_name in group_formats)
    )
    pill_scope_order = (
        ("summary", t("Итоги", "AI Notes")),
        ("transcript", t("Расшифровка", "Transcript")),
        ("combined", t("Все вместе", "Everything")),
    )
    scope_pills_html = "".join(
        (
            f'<button type="button" class="content-export-scope-pill'
            f'{" is-active" if scope_key == initial_scope else ""}" '
            f'data-export-scope-pill="{scope_key}" '
            f'aria-pressed="{"true" if scope_key == initial_scope else "false"}"'
            + (
                ""
                if (
                    scope_states[scope_key].state == "available"
                    or (scope_key == "summary" and scope_states[scope_key].state == "partial")
                )
                else f' disabled title="{escape(state_labels[scope_states[scope_key].state])}"'
            )
            + f">{escape(pill_label)}</button>"
        )
        for scope_key, pill_label in pill_scope_order
    )
    pill_format_meta = (
        ("txt", t("Текст", "Text"), ".txt"),
        ("md", "Markdown", ".md"),
        ("srt", t("Субтитры", "Subtitles"), ".srt"),
        ("vtt", "WebVTT", ".vtt"),
        ("json", "JSON", ".json"),
        ("csv", "CSV", ".csv"),
        ("xlsx", "Excel", ".xlsx"),
    )
    first_format = next(
        (fmt for fmt, _, _ in pill_format_meta if fmt in initial_formats),
        next(iter(initial_formats), "txt"),
    )
    format_pills_html = "".join(
        f'<button type="button" class="content-export-format-pill'
        f'{" is-active" if fmt == first_format else ""}" '
        f'data-export-format-pill="{fmt}" '
        f'aria-pressed="{"true" if fmt == first_format else "false"}">'
        f"<strong>{escape(short_label)}</strong><span>{escape(ext_label)}</span></button>"
        for fmt, short_label, ext_label in pill_format_meta
        if fmt in initial_formats
    )
    options_hidden = (
        "" if initial_scope != "summary" and first_format in {"txt", "md"} else " hidden"
    )
    result_id = str(capability.processing_result_id or "")
    outcome_id = str(capability.outcome_set_id or "")
    submit_label = (
        t("Сохранить…", "Save…") if embedded else t("Скачать файл", "Download file")
    )
    delivery_mode = "save" if embedded else "download"
    audio_row = (
        '<div class="content-export-file-row">'
        f'<span class="content-export-file-row__label">{_ui_icon("audio")}<span>{escape(t("Аудиозапись", "Audio recording"))}</span></span>'
        f'<a class="content-export-audio-btn" href="{escape(audio_download_href)}">'
        f'{_ui_icon("download")}<span>{escape(t("Скачать запись", "Download audio"))}</span></a></div>'
        if audio_download_href
        else ""
    )
    what_to_save = escape(t("Что сохранить", "What to export"))
    format_heading = escape(t("Формат", "Format"))
    return f"""
      <dialog id="content-export-dialog" class="content-export-dialog" data-content-export-dialog aria-labelledby="content-export-title">
        <form
          class="content-export-form"
          data-content-export-form
          data-endpoint="{escape(endpoint or f"/api/v1/cabinet/meetings/{review.meeting.meeting_id}/content-exports")}"
          data-processing-result-id="{escape(result_id)}"
          data-outcome-set-id="{escape(outcome_id)}"
          data-csrf-token="{escape(csrf_token or "")}"
          data-export-delivery="{delivery_mode}"
          {format_data}
        >
          <header class="content-export-header">
            <h2 id="content-export-title" tabindex="-1" data-export-dialog-title>{escape(t("Экспорт и файлы", "Export & files"))}</h2>
            <button type="button" class="icon-button content-export-close" aria-label="{escape(t("Закрыть экспорт", "Close export"))}" data-export-dialog-close>{_ui_icon("x")}</button>
          </header>
          <div class="content-export-body">
            <div class="sr-only" aria-hidden="true">
              <label>{what_to_save}<select name="content_scope" data-export-scope>{scope_options}</select></label>
              <label>{format_heading}<select name="format" data-export-format>{format_options}</select></label>
            </div>
            <div class="content-export-scope-pills" data-export-scope-pills role="group" aria-label="{what_to_save}">{scope_pills_html}</div>
            <div class="content-export-format-section">
              <span class="content-export-section-label">{format_heading}</span>
              <div class="content-export-format-pills" data-export-format-pills role="group" aria-label="{escape(t("Формат файла", "File format"))}">{format_pills_html}</div>
            </div>
            <div class="content-export-options" data-export-options-row{options_hidden}>
              <label data-export-option-speakers><input type="checkbox" name="include_speaker_labels" checked><span>{escape(t("Спикеры", "Speakers"))}</span></label>
              <label data-export-option-timestamps><input type="checkbox" name="include_timestamps" checked><span>{escape(t("Таймкоды", "Timestamps"))}</span></label>
            </div>
            <p class="content-export-status" data-export-status role="status" aria-live="polite" aria-atomic="true"></p>
            <div class="content-export-actions">
              <button type="button" class="quiet content-export-copy" data-export-copy>{_ui_icon("copy")}<span>{escape(t("Скопировать", "Copy"))}</span></button>
              <button type="submit" class="primary" data-export-submit>{escape(submit_label)}</button>
            </div>
          </div>
          {f'<footer class="content-export-footer">{audio_row}</footer>' if audio_row else ""}
        </form>
      </dialog>
    """


def _format_for_display(format_view):
    """Каталог версии 1 неизменяем; конвенция текста применяется к показу."""
    name = localized_template_name(format_view)
    purpose = localized_template_purpose(format_view)
    return replace(
        format_view,
        name=_copy_convention(name) if current_ui_lang() != "en" else name,
        purpose=_copy_convention(purpose) if current_ui_lang() != "en" else purpose,
    )

def _speaker_display_label(label: str) -> str:
    if label.startswith("SPEAKER_") and label.removeprefix("SPEAKER_").isdigit():
        return label
    if label.startswith("Speaker "):
        suffix = label.removeprefix("Speaker ").strip()
        if current_ui_lang() == "en":
            return f"Speaker {suffix}" if suffix else "Speaker"
        return f"Спикер {suffix}" if suffix else "Спикер"
    return _ui_text(label)


def _speaker_palette(speakers: SpeakerReviewState) -> dict[str, int]:
    palette: dict[str, int] = {}
    confirmed_index = 0
    for speaker in speakers.speakers:
        if speaker.confirmed:
            palette[speaker.speaker_key] = confirmed_index % 6 + 1
            confirmed_index += 1
        else:
            palette[speaker.speaker_key] = 0
    return palette


def _speaker_attribution_notice(review: MeetingReviewResponse) -> tuple[str, str] | None:
    if review.transcript.result_state != "degraded_provider_result":
        return None
    confirmed = any(speaker.confirmed for speaker in review.speakers.speakers)
    unconfirmed = any(not speaker.confirmed for speaker in review.speakers.speakers)
    if confirmed and unconfirmed:
        return (
            t("Часть речи без имени", "Some speech is unattributed"),
            t(
                "Этот фрагмент сохранен как «Спикер не определен». Остальные реплики и имена не изменены.",
                "This segment was saved as Unknown speaker. Other turns and speaker names remain unchanged.",
            ),
        )
    if confirmed:
        return (
            t("Спикеры показаны", "Speakers shown"),
            t(
                "Реплики и имена показаны по доступным данным. Текст записи сохранен.",
                "Turns and names are shown from available data. The transcript text is preserved.",
            ),
        )
    return (
        t("Текст записи сохранен", "Transcript saved"),
        t(
            "Надежно разделить голоса не удалось, поэтому реплики показаны без имен.",
            "Voices could not be reliably separated, so turns are shown without speaker names.",
        ),
    )


def _notes_source_label(source_basis: str) -> str:
    return {
        "blocked": t("заблокировано", "blocked"),
        "not_supported": t("не поддерживается", "not supported"),
        "policy_deferral": t("отложено политикой", "deferred by policy"),
        "transcript_only": t("только расшифровка", "transcript only"),
        "processing_status": t("итоги еще готовятся", "AI Notes still generating"),
        "stored_output": t("сохраненные итоги", "saved AI Notes"),
    }.get(source_basis, _ui_text(source_basis))


def _notes_title(title: str) -> str:
    if current_ui_lang() == "en":
        return title
    return {
        "Summary": "Кратко",
        "Key points": "Ключевое",
        "Decisions": "Решения",
        "Action Items": "Действия",
        "Follow-ups": "Продолжение",
        "Risks": "Риски",
        "Questions": "Вопросы",
        "Evidence": "Фрагменты",
    }.get(title, _ui_text(title))


def _ui_icon(name: str) -> str:
    return render_icon(name)


def _row_shows_readiness(label: str | None) -> bool:
    return label is not None and label not in {
        "Расшифровка и итоги готовы",
        "Transcript and AI Notes ready",
    }


def _render_meeting_row(
    item: MeetingListItem,
    *,
    embedded: bool,
    selected: bool = False,
    csrf_token: str | None = None,
    time_basis: cabinet_view_models.MeetingListTimeBasis = "meeting",
) -> str:
    presentation = cabinet_view_models.meeting_list_row_presentation(
        item,
        time_basis=time_basis,
    )
    meeting_path = f"{_base_path(embedded)}/{item.meeting_id}"
    delete_action = f"{meeting_path}/deletion-requests"
    row_state_classes = ""
    if presentation.status_label is not None:
        row_state_classes += " has-status"
    if selected:
        row_state_classes += " is-selected"
    source_icon = render_icon(presentation.media_kind)
    source_label = presentation.media_label
    title = escape(presentation.display_title)
    id_base = f"meeting-{item.meeting_id}"
    duration_id = f"{id_base}-duration"
    status_id = f"{id_base}-status"
    readiness_id = f"{id_base}-readiness"
    time_id = f"{id_base}-time"
    described_by = [duration_id]
    if presentation.status_label is not None:
        described_by.append(status_id)
    if _row_shows_readiness(presentation.content_readiness_label):
        described_by.append(readiness_id)
    described_by.append(time_id)
    link_described_by_value = " ".join(
        described_by[:-1]
        if presentation.display_title in {"Запись", "Загруженная запись", "Recording", "Uploaded recording"}
        else described_by
    )
    row_meta = _render_meeting_row_meta(
        presentation,
        meeting_path=meeting_path,
        status_id=status_id,
        readiness_id=readiness_id,
    )
    meta_html = f'<span class="row-meta">{row_meta}</span>' if row_meta else ""
    can_manage_lifecycle = item.access.state == "owner" or item.access.can_manage_team_visibility
    selection_control = (
        f'<label class="row-select-hit"><input class="row-check" type="checkbox" '
        f'data-meeting-select aria-label="{escape(t("Выбрать встречу {ctx}", "Select meeting {ctx}", ctx=f"{presentation.display_title}, {presentation.time_label}"))}"></label>'
        if can_manage_lifecycle
        else '<span class="row-select-hit row-contextual-placeholder" aria-hidden="true"></span>'
    )
    csrf_field = (
        f'<input type="hidden" name="csrf_token" value="{escape(csrf_token)}">'
        if csrf_token
        else ""
    )
    delete_label = escape(t("Удалить", "Delete"))
    delete_control = (
        f"""
        <form class="row-delete-form" method="post" action="{delete_action}" data-row-delete-form>
          {csrf_field}
          <input type="hidden" name="confirmation_boundary" value="{escape(BOUNDED_DELETE_COPY)}">
          <button class="row-delete icon-button" type="button" data-row-delete aria-label="{escape(t("Удалить встречу {ctx}", "Delete meeting {ctx}", ctx=f"{presentation.display_title}, {presentation.time_label}"))}" title="{delete_label}">{render_icon("trash")}</button>
          <noscript><button class="row-delete-noscript" type="submit">{delete_label}</button></noscript>
        </form>
        """
        if can_manage_lifecycle
        else '<span class="row-delete-form row-contextual-placeholder" aria-hidden="true"></span>'
    )
    time_value = cabinet_view_models.meeting_time_value(item, time_basis=time_basis)
    start_value = cabinet_view_models.meeting_time_value(item, time_basis="meeting")

    def instant_attribute(value: datetime | None) -> str:
        return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat() if value else ""

    time_prefix = (
        t("Обновлено ", "Updated ")
        if time_basis == "updated"
        else (t("Загружено ", "Uploaded ") if item.started_at is None and item.source == "manual_upload" else "")
    )
    time_markup = (
        f"{time_prefix}{user_time_element(time_value)}"
        if time_value
        else escape(t("Без даты", "No date"))
    )
    if item.access.state in {"team", "shared"}:
        access_icon = (
            f'<span class="row-access-icon row-access-icon--shared" title="{escape(item.access.label)}" aria-hidden="true">'
            f'{render_icon("users-round")}</span>'
        )
    else:
        access_icon = (
            f'<span class="row-access-icon row-access-icon--private" title="{escape(item.access.label)}" aria-hidden="true">'
            f'{render_icon("lock")}</span>'
        )
    return f"""
      <li class="meeting-row cabinet-row{row_state_classes}" data-meeting-row data-meeting-id="{item.meeting_id}" data-summary-pending="{'true' if item.notes_action_truth.summary.state == 'processing' else 'false'}" data-processing-transcript-visible="{str(item.transcript_available).lower()}" data-sort-started="{instant_attribute(start_value)}" data-sort-updated="{instant_attribute(item.updated_at)}" data-sort-duration="{item.duration_seconds}" data-sort-title="{title}">
        <span class="row-leading">
          {selection_control}
          <span class="row-icon" data-media-kind="{source_label}" aria-hidden="true">{source_icon}</span>
        </span>
        <div class="meeting-content">
          <span class="meeting-heading">
            <a class="meeting-title" data-meeting-open href="{meeting_path}" aria-label="{escape(presentation.open_accessible_name)}" aria-describedby="{link_described_by_value}"><span class="row-title">{title}</span></a>
            <span class="meeting-duration muted" id="{duration_id}">{escape(presentation.duration_label)}</span>
          </span>
          {meta_html}
        </div>
        {delete_control}
        {access_icon}
        <span class="meeting-date" id="{time_id}">{time_markup}</span>
      </li>
    """


def _render_meeting_row_meta(
    presentation: cabinet_view_models.MeetingListRowPresentation,
    *,
    meeting_path: str,
    status_id: str,
    readiness_id: str,
) -> str:
    status = ""
    if presentation.status_label is not None:
        progress_attrs = (
            f' data-upload-progress-active data-upload-progress-percent="{presentation.progress_percent}"'
            if presentation.progress_percent is not None
            else ""
        )
        status = (
            f'<span class="meeting-status" id="{status_id}" '
            f'data-status-kind="{escape(presentation.status_kind or "")}"'
            f"{progress_attrs}>"
            f"{escape(presentation.status_label)}</span>"
        )
    progress = ""
    if presentation.progress_percent is not None:
        percent = presentation.progress_percent
        progress = f"""
          <span class="upload-progress-meter" role="progressbar" aria-label="{escape(t("Прогресс отправки записи", "Recording upload progress"))}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{percent}">
            <span class="upload-progress-meter__bar" style="width: {percent}%"></span>
          </span>
        """
    action = ""
    if presentation.status_kind == "calendar_choice":
        action = (
            f'<a class="mini-link calendar-context-list-action" '
            f'href="{meeting_path}#calendar-context-chooser" '
            f'aria-label="{escape(t("Выбрать встречу {ctx}", "Choose meeting {ctx}", ctx=f"{presentation.display_title}, {presentation.time_label}"))}">'
            f'{escape(t("Выбрать встречу", "Choose meeting"))}</a>'
        )
    retry_class = {
        "failed": "terminal",
        "limited": "retryable",
    }.get(presentation.status_kind or "", "")
    retry_attr = f' data-processing-retry-class="{retry_class}"' if retry_class else ""
    readiness_text = presentation.content_readiness_label
    readiness = (
        f'<span class="meeting-content-readiness" id="{readiness_id}"{retry_attr}>'
        f"{escape(readiness_text)}</span>"
        if _row_shows_readiness(readiness_text)
        else ""
    )
    return status + progress + readiness + action


def _render_calendar_series(key: str, *, embedded: bool) -> str:
    return f"""
      <details class="calendar-series" data-calendar-series="{escape(key)}">
        <summary>{_ui_icon("chevron-right")}<span>{escape(t("Даты и записи", "Dates & recordings"))}</span></summary>
        <div class="calendar-series__body">
          <div class="calendar-series__toolbar">
            <div class="calendar-series__views" role="group" aria-label="{escape(t("Период встреч", "Meeting range"))}">
              <button type="button" data-calendar-series-view="upcoming" aria-pressed="true">{escape(t("Ближайшие даты", "Upcoming dates"))}</button>
              <button type="button" data-calendar-series-view="history" aria-pressed="false">{escape(t("История", "History"))}</button>
            </div>
            <span class="calendar-series__scope" data-calendar-series-scope>{escape(t("Ближайшие 30 дней", "Next 30 days"))}</span>
          </div>
          <div data-calendar-series-rows></div>
          <p class="calendar-series__status" role="status" aria-live="polite" data-calendar-series-status></p>
          <button type="button" class="calendar-series__more" data-calendar-series-more hidden>{escape(t("Еще даты", "More dates"))}</button>
          <details class="calendar-series__help">
            <summary>{_ui_icon("info")}<span>{escape(t("О данных календаря", "About calendar data"))}</span></summary>
            <p>{escape(t(
                "Здесь доступны сохраненные даты за последние 180 дней и ближайшие 30 дней. Полная история календаря может быть недоступна. Показаны найденные связанные записи; отсутствие ссылки не означает, что записи нет.",
                "Saved dates from the past 180 days and next 30 days are shown here. Full calendar history may be unavailable. Linked recordings are shown when matched; a missing link does not mean no recording exists.",
            ))}</p>
            <a href="{'/desktop' if embedded else ''}/meetings">{escape(t("Ко всем встречам", "All meetings"))}</a>
          </details>
        </div>
      </details>
    """


def _render_upcoming_recurring(response: MeetingListResponse, *, embedded: bool) -> str:
    generated_at = (
        response.generated_at
        if response.generated_at.tzinfo is not None
        else response.generated_at.replace(tzinfo=UTC)
    )
    rows: list[str] = []
    for item in response.items:
        started_at = item.started_at
        previous = item.previous_recurring_meeting
        if started_at is None or previous is None:
            continue
        normalized_start = (
            started_at if started_at.tzinfo is not None else started_at.replace(tzinfo=UTC)
        )
        if normalized_start.astimezone(UTC) <= generated_at.astimezone(UTC):
            continue
        rows.append(
            f"""
              <div class="calendar-upcoming-recurring">
                <strong>{escape(item.title)}</strong>
                {
                _render_previous_recurring_pointer(
                    previous,
                    embedded=embedded,
                    timezone_offset_minutes=item.recording_display_timezone_offset_minutes,
                    show_title=True,
                )
            }
              </div>
            """
        )
    if rows:
        return f'<div class="calendar-upcoming-list">{"".join(rows)}</div>'
    return ""


_SHORT_MONTHS_RU = (
    "",
    "Янв",
    "Фев",
    "Мар",
    "Апр",
    "Май",
    "Июн",
    "Июл",
    "Авг",
    "Сен",
    "Окт",
    "Ноя",
    "Дек",
)

_SHORT_MONTHS_EN = (
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def _render_calendar_date_badge(target_date: date, today: date) -> str:
    if target_date == today:
        return (
            '<span class="calendar-date-badge is-today" aria-hidden="true">'
            f'<span class="calendar-date-badge__month">{escape(t("Сегодня", "Today"))}</span>'
            f'<span class="calendar-date-badge__day">{target_date.day}</span>'
            "</span>"
        )
    months = _SHORT_MONTHS_EN if current_ui_lang() == "en" else _SHORT_MONTHS_RU
    month_label = months[target_date.month]
    return (
        '<span class="calendar-date-badge" aria-hidden="true">'
        f'<span class="calendar-date-badge__month">{month_label}</span>'
        f'<span class="calendar-date-badge__day">{target_date.day}</span>'
        "</span>"
    )


def _render_home_upcoming(
    response: MeetingListResponse,
    *,
    calendar_surface: cabinet_view_models.CalendarSettingsSurfaceView | None,
    embedded: bool,
    display_timezone: str,
) -> str:
    if calendar_surface is None:
        return _render_upcoming_recurring(response, embedded=embedded)

    recurring_content = _render_upcoming_recurring(response, embedded=embedded)

    settings_href = (
        "/desktop/settings/integrations/calendar" if embedded else "/settings/integrations/calendar"
    )
    preview = (
        calendar_surface.overview
        if calendar_surface.overview_loaded
        else calendar_surface.preview[:4]
    )
    upcoming_refresh_at = (
        min((item.ends_at for item in preview), default=None)
        if calendar_surface.preferences.show_upcoming_time
        else None
    )
    source_states = {source.sync_health_state for source in calendar_surface.sources}
    credential_issue = bool(source_states & {"credential_failed", "failed_closed"})
    provider_issue = bool(source_states & {"provider_unavailable", "rate_limited"})
    today = local_datetime(datetime.now(UTC)).date()
    today_badge = _render_calendar_date_badge(today, today)

    def _upcoming_notice_row(
        title: str, detail: str, action_label: str | None = None
    ) -> str:
        resolved_action = action_label if action_label is not None else t("Настроить", "Configure")
        return (
            '<div class="calendar-home-upcoming__row calendar-home-upcoming__row--notice">'
            f"{today_badge}"
            f'<div class="calendar-home-upcoming__empty"><strong>{escape(title)}</strong>'
            f"<p>{escape(detail)}</p></div>"
            f'<a class="calendar-home-upcoming__settings" href="{settings_href}">{escape(resolved_action)}</a>'
            "</div>"
        )

    if credential_issue and not preview:
        body = (
            '<div class="calendar-home-upcoming__list">'
            + _upcoming_notice_row(
                t("Нужно переподключить календарь", "Calendar needs reconnection"),
                t(
                    "Откройте настройки и восстановите доступ. Ручная запись по-прежнему доступна.",
                    "Open settings to restore access. Manual recording remains available.",
                ),
            )
            + "</div>"
        )
    elif provider_issue and not preview:
        body = (
            '<div class="calendar-home-upcoming__list">'
            + _upcoming_notice_row(
                t("Календарный сервис недоступен", "Calendar service unavailable"),
                t(
                    "Попробуйте позже. GRAF не показывает устаревшее событие как актуальное.",
                    "Try again later. GRAF does not display stale events as current.",
                ),
            )
            + "</div>"
        )
    elif preview:
        def _upcoming_meta(item: cabinet_view_models.UpcomingPreviewItemView) -> str:
            parts: list[str] = []
            if item.series_key:
                repeat_label = escape(t("Повторяющаяся встреча", "Recurring meeting"))
                parts.append(
                    f"<span class=calendar-series__repeat role='img' title='{repeat_label}' aria-label='{repeat_label}'>↻</span>"
                )
            if not item.meeting_link_present:
                parts.append(
                    t("без ссылки", "no link") if parts else t("Без ссылки", "No link")
                )
            if item.sync_confidence_state == "stale":
                parts.append(
                    t("данные могут быть устаревшими", "data may be stale")
                    if parts
                    else t("Данные могут быть устаревшими", "Data may be stale")
                )
            elif item.sync_confidence_state == "updating":
                parts.append(
                    t("обновляется", "updating") if parts else t("Обновляется", "Updating")
                )
            return f'<small>{" · ".join(parts)}</small>' if parts else ""

        def _upcoming_time_range(item: cabinet_view_models.UpcomingPreviewItemView) -> str:
            if not calendar_surface.preferences.show_upcoming_time:
                return f'<span class="calendar-home-upcoming__time-hidden">{escape(t("Время скрыто настройкой", "Time hidden by settings"))}</span>'
            if item.all_day:
                label = t("Весь день", "All day")
            else:
                start_t = format_user_datetime(item.starts_at, time_only=True)
                end_t = format_user_datetime(item.ends_at, time_only=True)
                label = f"{start_t} – {end_t}" if end_t != start_t else start_t
            full_label = format_user_datetime(
                item.starts_at.date() if item.all_day else item.starts_at, show_zone=True
            )
            return (
                f'<time datetime="{escape(item.starts_at.isoformat())}" '
                f'title="{escape(full_label)}" aria-label="{escape(full_label)}">{escape(label)}</time>'
            )

        notice_row = (
            _upcoming_notice_row(
                "Нужно переподключить календарь",
                "Откройте настройки и восстановите доступ. Ручная запись по-прежнему доступна.",
            )
            if credential_issue
            else ""
        )
        has_today = any(local_datetime(item.starts_at).date() == today for item in preview)
        today_empty_row = (
            '<div class="calendar-home-upcoming__row calendar-home-upcoming__row--today-empty">'
            f"{today_badge}"
            f'<div class="calendar-home-upcoming__today-copy"><span class="muted">{escape(t("На сегодня встреч нет", "No meetings today"))}</span></div>'
            "</div>"
            if not has_today and not notice_row
            else ""
        )
        rows = "".join(
            f"""
            <article class="calendar-home-upcoming__row">
              {_render_calendar_date_badge(local_datetime(item.starts_at).date(), today)}
              <div class="calendar-home-upcoming__body">
                <strong>{escape(item.title if calendar_surface.preferences.show_upcoming_title else t("Название скрыто настройкой", "Title hidden by settings"))}</strong>
                <div class="calendar-home-upcoming__sub">
                  {_upcoming_time_range(item)}
                  {_upcoming_meta(item)}
                </div>
              </div>
              <div class="calendar-home-upcoming__actions">
                {f'<a class="button quiet calendar-home-upcoming__join" data-calendar-join="{escape(item.event_id)}" target="_blank" rel="noopener noreferrer" href="/api/v1/calendar/events/{escape(item.event_id)}/open">{escape(t("Подключиться", "Join"))}</a>' if item.open_meeting_available else ""}
                <span data-calendar-join-status role="status" aria-live="polite"></span>
              </div>
              {_render_calendar_series(item.series_key, embedded=embedded) if item.series_key else ''}
            </article>
            """
            for item in preview
        )
        body = f'<div class="calendar-home-upcoming__list">{notice_row}{today_empty_row}{rows}</div>'
    elif not calendar_surface.sources:
        body = (
            '<div class="calendar-home-upcoming__list">'
            '<div class="calendar-home-upcoming__row calendar-home-upcoming__row--notice">'
            f"{today_badge}"
            f'<div class="calendar-home-upcoming__empty"><strong>{escape(t("Подключите календарь", "Connect a calendar"))}</strong>'
            f'<p data-platform-copy="{escape(t("GRAF покажет ближайшие встречи здесь и в меню приложения, но не начнет запись автоматически.", "GRAF will show upcoming meetings here and in the app menu, without starting recording automatically."))}">{escape(t("GRAF покажет ближайшие встречи здесь и в строке меню macOS, но не начнет запись автоматически.", "GRAF will show upcoming meetings here and in the macOS menu bar, without starting recording automatically."))}</p></div>'
            f'<a class="calendar-home-upcoming__settings" href="{settings_href}">{escape(t("Настроить", "Configure"))}</a>'
            "</div></div>"
        )
    elif calendar_surface.selected_calendar_count_total == 0:
        body = (
            '<div class="calendar-home-upcoming__list">'
            + _upcoming_notice_row(
                t("Выберите календари внутри источника", "Select calendars to display"),
                t(
                    "До выбора календарей встречи и подсказки не появляются.",
                    "Meetings and prompts will not appear until you select at least one calendar.",
                ),
                t("Выбрать", "Select"),
            )
            + "</div>"
        )
    else:
        body = (
            '<div class="calendar-home-upcoming__list">'
            '<div class="calendar-home-upcoming__row calendar-home-upcoming__row--today-empty">'
            f"{today_badge}"
            f'<div class="calendar-home-upcoming__today-copy"><span class="muted">{escape(t("На сегодня встреч нет", "No meetings today"))}</span></div>'
            f'<a class="calendar-home-upcoming__settings" href="{settings_href}">{escape(t("Календарь", "Calendar"))}</a>'
            "</div></div>"
        )

    cal_settings_aria = escape(t("Настроить календарь", "Calendar settings"))
    return f"""
      <details class="calendar-home-upcoming" data-calendar-live="upcoming" data-calendar-show-title="{str(calendar_surface.preferences.show_upcoming_title).lower()}" data-calendar-show-time="{str(calendar_surface.preferences.show_upcoming_time).lower()}" open{f' data-calendar-upcoming-refresh-at="{escape(upcoming_refresh_at.isoformat())}"' if upcoming_refresh_at is not None else ''}>
        <summary class="calendar-home-upcoming__header">
          <span class="calendar-home-upcoming__title">{escape(t("Ближайшие", "Upcoming"))}{render_icon("chevron-down")}</span>
          <a class="calendar-home-upcoming__gear" href="{settings_href}" aria-label="{cal_settings_aria}" title="{cal_settings_aria}">{render_icon("settings")}</a>
        </summary>
        <div class="calendar-home-upcoming__card">
          {body}
          {recurring_content}
          <p data-calendar-refresh-status role="status" aria-live="polite" hidden></p>
        </div>
      </details>
    """


def _home_upcoming_time_label(value: datetime, timezone_name: str, *, all_day: bool = False) -> str:
    if all_day:
        return t(
            "{date}, весь день",
            "{date}, all day",
            date=format_user_datetime(value.date()),
        )
    localized = local_datetime(value)
    today = local_datetime(datetime.now(UTC)).date()
    day_label = (
        t("Сегодня", "Today")
        if localized.date() == today
        else t("Завтра", "Tomorrow")
        if localized.date() == today + timedelta(days=1)
        else ""
    )
    return (
        f"{day_label}, {format_user_datetime(value, time_only=True)}"
        if day_label else format_user_datetime(value)
    )


def _render_previous_recurring_pointer(
    previous: PreviousRecurringMeetingView,
    *,
    embedded: bool,
    timezone_offset_minutes: int | None,
    show_title: bool = False,
) -> str:
    date = cabinet_view_models.short_date_label(
        previous.started_at,
        timezone_offset_minutes=timezone_offset_minutes,
    )
    readiness = {
        "notes_ready": t("Итоги готовы", "AI Notes ready"),
        "transcript_ready": t("Расшифровка готова", "Transcript ready"),
        "processing": t("Обрабатывается", "Processing"),
        "unavailable": "",
    }[previous.readiness_state]
    href = f"{_base_path(embedded)}/{previous.meeting_id}"
    if show_title:
        title = (
            f'<span class="muted calendar-recurring-title">{escape(previous.safe_title)}</span>'
            if previous.safe_title
            else ""
        )
        readiness_copy = (
            f'<span class="muted calendar-recurring-readiness">{escape(readiness)}</span>'
            if readiness
            else ""
        )
        aria_label = t("Открыть запись серии за {date}", "Open previous series recording from {date}", date=date)
    else:
        title = ""
        readiness_copy = ""
        aria_label = ", ".join(
            value for value in (previous.safe_title or t("Запись серии", "Series recording"), date, readiness) if value
        )
    return f"""
      <div class="calendar-recurring-pointer" data-previous-recurring-meeting>
        <div class="section-title">{escape(t("В серии", "In series"))}</div>
        {title}
        <a class="mini-link" href="{href}" aria-label="{escape(aria_label)}">{escape(t("Предыдущая встреча · {date}", "Previous meeting · {date}", date=date))}</a>
        {readiness_copy}
      </div>
    """


def _render_calendar_context_chooser(
    review: MeetingReviewResponse,
    *,
    embedded: bool,
    csrf_token: str | None,
) -> str:
    context = review.calendar_context
    if context is None:
        return ""
    detail = review.calendar_context_detail
    candidates = list(
        detail.candidates if detail is not None else getattr(context, "candidates", [])
    )
    can_change = (
        detail.can_change if detail is not None else bool(getattr(context, "can_change", False))
    )
    if not can_change or not candidates:
        return ""
    is_ambiguity = context.state == "ambiguous"
    mode = "ambiguity" if is_ambiguity else "correction"
    reason = "ambiguity_resolution" if is_ambiguity else "correction"
    helper_copy = (
        t(
            "Несколько встреч подходят по времени. GRAF ничего не выбрал.",
            "Multiple events overlap this time. GRAF did not choose one automatically.",
        )
        if is_ambiguity
        else t(
            "Выберите правильную встречу. Текущий контекст изменится только после сохранения.",
            "Choose the matching meeting. The current context will only change after you save.",
        )
    )
    chip_copy = t("Нужен выбор", "Selection needed") if is_ambiguity else t("Изменение", "Change")
    meeting_path = f"{_base_path(embedded)}/{review.meeting.meeting_id}"
    choose_action = f"{meeting_path}/calendar-context/choose"
    continue_action = f"{meeting_path}/calendar-context/continue-without"
    csrf_field = _calendar_context_csrf_field(csrf_token)
    timezone_offset = review.meeting.recording_display_timezone_offset_minutes or 0
    choices: list[str] = []
    for candidate in candidates:
        title = candidate.safe_title or t("Встреча без названия", "Untitled meeting")
        starts_at = _calendar_context_time(candidate.starts_at, timezone_offset)
        ends_at = _calendar_context_time(candidate.ends_at, timezone_offset)
        choices.append(
            f"""
              <label class="calendar-context-choice">
                <input type="radio" name="event_id" value="{candidate.event_id}" required>
                <span class="calendar-context-choice__body">
                  <strong>{escape(title)}</strong>
                  <span class="muted">{escape(candidate.safe_source_label)} · {starts_at}–{ends_at}</span>
                </span>
              </label>
            """
        )
    continue_without = (
        f"""
        <form method="post" action="{continue_action}"
          data-hx-post="{continue_action}" data-hx-target="#cabinet-main"
          data-hx-select="#cabinet-main" data-hx-swap="outerHTML">
          {csrf_field}
          <button type="submit" class="secondary">{escape(t("Продолжить без календаря", "Continue without calendar"))}</button>
        </form>
        """
        if is_ambiguity
        else ""
    )
    return f"""
      <section class="panel calendar-context-chooser" id="calendar-context-chooser"
        data-calendar-context-chooser data-calendar-context-mode="{mode}"
        aria-labelledby="calendar-context-chooser-heading" tabindex="-1" autofocus>
        <div class="panel-head">
          <h2 id="calendar-context-chooser-heading">{escape(t("Календарный контекст", "Calendar context"))}</h2>
          <span class="chip warning">{escape(chip_copy)}</span>
        </div>
        <p class="truth-copy" id="calendar-context-choice-help">{escape(helper_copy)}</p>
        <form method="post" action="{choose_action}"
          data-hx-post="{choose_action}" data-hx-target="#cabinet-main"
          data-hx-select="#cabinet-main" data-hx-swap="outerHTML">
          {csrf_field}
          <input type="hidden" name="context_reason" value="{reason}">
          <fieldset aria-describedby="calendar-context-choice-help">
            <legend>{escape(t("Выберите встречу", "Choose a meeting"))}</legend>
            <div class="calendar-context-choices">{"".join(choices)}</div>
          </fieldset>
          <div class="row-actions">
            <button type="submit">{escape(t("Сохранить выбор", "Save selection"))}</button>
          </div>
        </form>
        {continue_without}
        <div id="calendar-context-result" class="truth-copy" aria-live="polite"></div>
      </section>
    """


def _render_calendar_context(
    review: MeetingReviewResponse,
    *,
    embedded: bool,
    csrf_token: str | None,
    focus_heading: bool = False,
) -> str:
    context = review.calendar_context
    if context is None:
        return ""
    roster = review.calendar_roster
    roster_rows = ""
    roster_heading = ""
    roster_copy = ""
    if roster is not None and roster.available:
        roster_heading = (
            f'<div class="section-title">{escape(t("Участники из календаря · {count}", "Calendar attendees · {count}", count=roster.participant_count))}</div>'
        )
        roster_rows = "".join(
            f'<div class="state-row"><span>{escape(participant.display_name or t("Участник", "Participant"))}</span>'
            f'<span class="muted">{escape(_calendar_participant_label(participant.participant_kind))}</span></div>'
            for participant in roster.participants
        )
        roster_copy = t(
            "Приглашенные участники, не подтвержденные спикеры",
            "Invited attendees, not verified speakers",
        )
    elif context.state in {"matched_auto", "matched_user"}:
        roster_copy = t(
            "Список участников недоступен. Спикеры определяются отдельно по записи.",
            "Attendee list is unavailable. Speakers are detected separately from the recording.",
        )
    elif context.reason_label is not None:
        roster_copy = context.reason_label
    chip_state = "ready" if context.state in {"matched_auto", "matched_user"} else "disabled"
    chip_label = (
        t("Автоматически", "Automatic")
        if context.state == "matched_auto"
        else t("Выбрано", "Selected")
        if context.state == "matched_user"
        else t("Без контекста", "No context")
    )
    detail = review.calendar_context_detail
    matched_event = ""
    if detail is not None and context.state in {"matched_auto", "matched_user", "legacy_linked"}:
        title = detail.matched_title or t("Событие календаря", "Calendar event")
        event_time = ""
        if detail.matched_event_starts_at is not None and detail.matched_event_ends_at is not None:
            starts_at = _calendar_context_time(
                detail.matched_event_starts_at,
                review.meeting.recording_display_timezone_offset_minutes or 0,
            )
            ends_at = _calendar_context_time(
                detail.matched_event_ends_at,
                review.meeting.recording_display_timezone_offset_minutes or 0,
            )
            event_time = f'<span class="muted">{starts_at}–{ends_at}</span>'
        if detail.matched_title is not None or event_time:
            matched_event = (
                '<div class="state-row calendar-context-event">'
                f"<strong>{escape(title)}</strong>{event_time}</div>"
            )
    previous_recurring = (
        _render_previous_recurring_pointer(
            detail.previous_recurring_meeting,
            embedded=embedded,
            timezone_offset_minutes=review.meeting.recording_display_timezone_offset_minutes,
        )
        if detail is not None and detail.previous_recurring_meeting is not None
        else ""
    )
    clear_action = f"{_base_path(embedded)}/{review.meeting.meeting_id}/calendar-context/clear"
    change_href = (
        f"{_base_path(embedded)}/{review.meeting.meeting_id}"
        "?calendar_context_action=change#calendar-context-chooser"
    )
    change_action = ""
    if detail is not None and detail.can_change and context.state != "ambiguous":
        change_action = f'<a class="button quiet" href="{change_href}">{escape(t("Изменить", "Change"))}</a>'
    clear_confirmation = ""
    if (
        context.state in {"matched_auto", "matched_user", "legacy_linked"}
        and detail is not None
        and detail.can_clear
    ):
        clear_confirmation = f"""
          <form class="calendar-context-clear" method="post" action="{clear_action}"
            data-hx-post="{clear_action}" data-hx-target="#cabinet-main"
            data-hx-select="#cabinet-main" data-hx-swap="outerHTML">
            {_calendar_context_csrf_field(csrf_token)}
            <p class="truth-copy">{escape(t("Контекст и список приглашенных исчезнут. Название записи останется прежним.", "Calendar context and attendees will be removed. The recording title will stay the same."))}</p>
            <button type="submit" class="secondary">{escape(t("Убрать контекст", "Remove context"))}</button>
          </form>
        """
    heading_focus = ' tabindex="-1" autofocus' if focus_heading else ""
    return f"""
      <section class="calendar-context" aria-labelledby="calendar-context-heading" data-calendar-context-state="{escape(context.state)}">
        <h3 id="calendar-context-heading"{heading_focus}>{escape(t("Контекст встречи", "Meeting context"))}</h3>
        <div class="state-row">
          <strong>{escape(context.label)}</strong>
          <span class="chip {chip_state}">{escape(chip_label)}</span>
        </div>
        {matched_event}
        {roster_heading}
        <div class="truth-copy">{escape(roster_copy)}</div>
        <div class="state-list">{roster_rows}</div>
        {previous_recurring}
        {change_action}
        {clear_confirmation}
      </section>
    """


def _calendar_context_time(value, timezone_offset_minutes: int) -> str:
    return str(user_time_element(value))


def _calendar_context_csrf_field(csrf_token: str | None) -> str:
    if not csrf_token:
        return ""
    return f'<input type="hidden" name="csrf_token" value="{escape(csrf_token)}">'


def _calendar_participant_label(kind: str) -> str:
    return {
        "organizer": t("Организатор", "Organizer"),
        "required_attendee": t("Участник", "Attendee"),
        "optional_attendee": t("Необязательный участник", "Optional attendee"),
        "resource": t("Ресурс", "Resource"),
        "room": t("Комната", "Room"),
        "group": t("Группа", "Group"),
    }.get(kind, t("Участник", "Attendee"))


def _render_list_delete_dialog() -> str:
    bounded_copy = t(
        "Запись будет удалена везде, где ее контролирует GRAF. Уже скачанные или экспортированные копии, а также тексты, прочитанные ИИ-агентами, могут оставаться вне контроля GRAF.",
        "This recording will be deleted everywhere GRAF controls. Previously downloaded or exported copies, as well as text already read by AI agents, may remain outside GRAF control.",
    )
    title_one = escape(t("Удалить запись?", "Delete recording?"))
    title_many = escape(t("Удалить записи?", "Delete recordings?"))
    return f"""
      <dialog class="delete-dialog" data-delete-dialog data-title-one="{title_one}" data-title-many="{title_many}">
        <h2 data-delete-title>{title_one}</h2>
        <p><span data-delete-count>{escape(t("Вы удаляете 1 запись.", "You are deleting 1 recording."))}</span> {escape(t("Это действие нельзя отменить.", "This action cannot be undone."))}</p>
        <p class="truth-copy" data-bounded-delete-copy="{escape(BOUNDED_DELETE_COPY)}">{escape(bounded_copy)}</p>
        <div class="dialog-actions">
          <button type="button" class="quiet" data-delete-cancel>{escape(t("Отмена", "Cancel"))}</button>
          <button type="button" class="danger-button" data-delete-confirm>{escape(t("Удалить", "Delete"))}</button>
        </div>
        <div class="dialog-error" data-delete-error hidden>{escape(t("Не удалось удалить запись. Попробуйте еще раз.", "Could not delete the recording. Please try again."))}</div>
      </dialog>
    """


def _result_view_proof_attribute(proof: str | None) -> str:
    return f' data-result-view-proof="{escape(proof)}"' if proof else ""


def _render_transcript(
    segments: list[TranscriptSegmentView | TranscriptSpeakerTurnView],
    speaker_palette: dict[str, int],
    *, public: bool = False,
    result_view_proofs: Mapping[str, str] | None = None,
    rename_targets: Mapping[str, tuple[str, str]] | None = None,
) -> str:
    proofs = result_view_proofs or {}
    targets = {} if public else (rename_targets or {})
    return "\n".join(
        f"""
          <article class="segment speaker-color-{speaker_palette.get(segment.speaker_key, 0)}" data-transcript-turn {"data-public-turn" if public else ""} data-source-segments="{escape(_transcript_source_segment_ids(segment))}" data-speaker-key="{escape(segment.speaker_key)}" data-start-seconds="{escape(str(segment.start_seconds))}" data-end-seconds="{escape(str(segment.end_seconds))}" tabindex="-1">
            {_render_timestamp(segment, public=public)}
            <div class="speaker"><span class="dot" aria-hidden="true"></span>{_render_transcript_speaker_label(segment, targets.get(segment.speaker_key))}</div>
            <div class="text"{_result_view_proof_attribute(proofs.get(f'transcript:{index}') if segment.text.strip() else None)}>{escape(segment.text)}</div>
          </article>
        """
        for index, segment in enumerate(segments)
    )


def _transcript_rename_targets(
    review: MeetingReviewResponse,
    *,
    embedded: bool,
    shared_workspace_id: UUID | None = None,
) -> dict[str, tuple[str, str]]:
    """Спикеры, которых можно переименовать прямо в расшифровке.

    Адрес и права те же, что у отдельной формы имени спикера.
    """
    if not review.speakers.available or not review.speakers.can_rename:
        return {}
    shared_query = f"?workspace_id={shared_workspace_id}" if shared_workspace_id else ""
    return {
        speaker.speaker_key: (
            f"{_base_path(embedded)}/{review.meeting.meeting_id}/speakers/{speaker.speaker_key}{shared_query}",
            speaker.display_name or "",
        )
        for speaker in review.speakers.speakers
        if speaker.can_rename
    }


def _render_transcript_speaker_label(
    segment: TranscriptSegmentView | TranscriptSpeakerTurnView,
    target: tuple[str, str] | None,
) -> str:
    label = escape(_speaker_display_label(segment.speaker_label))
    if target is None:
        return f'<span class="speaker-label">{label}</span>'
    action, display_name = target
    return (
        f'<button type="button" class="speaker-rename" data-speaker-rename-open '
        f'data-speaker-rename-action="{escape(action)}" data-speaker-name-value="{escape(display_name)}" '
        f'aria-expanded="false" title="{escape(t("Переименовать спикера", "Rename speaker"))}">'
        f'<span class="speaker-label">{label}</span>'
        f'<span class="sr-only"> — {escape(t("переименовать спикера", "rename speaker"))}</span></button>'
    )


def _transcript_source_segment_ids(
    segment: TranscriptSegmentView | TranscriptSpeakerTurnView,
) -> str:
    source_ids = getattr(segment, "source_segment_ids", None)
    if source_ids:
        return " ".join(str(source_id) for source_id in source_ids)
    return str(getattr(segment, "segment_id", ""))


def _render_timestamp(segment: TranscriptSegmentView | TranscriptSpeakerTurnView, *, public: bool = False) -> str:
    if public:
        start_ms = int(segment.start_seconds * 1000)
        return (f'<a class="timestamp timestamp-seek" href="#recording?position_ms={start_ms}" '
                f'data-public-seek="{start_ms}">{escape(segment.timestamp_label)}</a>')
    if segment.seekable and segment.seek_seconds is not None:
        return (
            f'<button class="timestamp timestamp-seek" type="button" '
            f'data-seek-seconds="{escape(str(segment.seek_seconds))}">{escape(segment.timestamp_label)}</button>'
        )
    return f'<div class="timestamp">{escape(segment.timestamp_label)}</div>'


def _render_playback(
    review: MeetingReviewResponse,
    *,
    embedded: bool,
    csrf_token: str | None,
    playback_path: str | None = None,
    shared_workspace_id: UUID | None = None,
) -> str:
    playback_path = playback_path or review.playback.playback_path
    if review.playback.can_play and playback_path:
        speaker_palette = _speaker_palette(review.speakers)
        result_id = next((turn.processing_result_id for turn in review.transcript.speaker_turns if turn.processing_result_id), None)
        result_id = result_id or (review.content_exports.processing_result_id if review.content_exports else None)
        comment_access = review.access or review.meeting.access
        can_comment = bool(getattr(comment_access, "can_comment", False))
        comments_available = bool(comment_access and comment_access.can_view_full_meeting)
        comments_query = f"?workspace_id={shared_workspace_id}" if shared_workspace_id else ""
        comment_attrs = (
            f'data-meeting-id="{review.meeting.meeting_id}" data-workspace-id="{shared_workspace_id or ""}" '
            f'data-media-revision-id="{review.provenance.media_revision_id or ""}" data-processing-result-id="{result_id or ""}" '
            f'data-comments-url="/api/v1/cabinet/meetings/{review.meeting.meeting_id}/comments{comments_query}" '
            f'data-comments-can-comment="{str(can_comment).lower()}" data-comments-available="{str(comments_available).lower()}"'
        )
        return _render_available_playback(
            playback=review.playback, speakers_state=review.speakers.model_copy(update={"turns": review.speakers.turns or review.transcript.speaker_turns}),
            speaker_palette=speaker_palette, playback_path=playback_path,
            speaker_manager=_render_speaker_manager(review, embedded=embedded, csrf_token=csrf_token,
                speaker_palette=speaker_palette, shared_workspace_id=shared_workspace_id),
            comment_attrs=comment_attrs, comments_available=comments_available,
        )
    storage_action = (
        f'<span>{escape(t("Освободите место или обратитесь к владельцу пространства.", "Free up space or contact the workspace owner."))} '
        f'<a href="/billing">{escape(t("Объем хранилища", "Storage usage"))}</a></span>'
        if review.playback.reason_code == "storage_capacity_exceeded" and shared_workspace_id is None
        else f'<span>{escape(t("Обратитесь к владельцу пространства, чтобы освободить место для аудио.", "Contact the workspace owner to free up audio storage space."))}</span>'
        if review.playback.reason_code == "storage_capacity_exceeded"
        else ""
    )
    focus_attribute = "" if review.playback.state == "preparing" else ' role="status" tabindex="0" aria-live="off"'
    state_classes = "is-unavailable"
    if review.playback.state != "unavailable":
        state_classes += f" is-{escape(review.playback.state)}"
    return f"""
      <section class="playback-bar detail-playback {state_classes}" data-playback-state="{escape(review.playback.state)}" data-playback-reason="{escape(review.playback.reason_code)}" data-source-mode="{escape(review.playback.source_mode)}" aria-label="{escape(t("Воспроизведение записи", "Audio playback"))}" aria-describedby="playback-live-status"{focus_attribute}>
        <span>{escape(review.playback.label)}</span>
        {storage_action}
        <span>{cabinet_view_models.format_duration(review.playback.duration_seconds)}</span>
      </section>
    """


def _render_available_playback(*, playback: PlaybackReviewState, speakers_state: SpeakerReviewState,
    speaker_palette: dict[str, int], playback_path: str, speaker_manager: str = "",
    comment_attrs: str = "", comments_available: bool = False) -> str:
    speakers = sorted(speakers_state.speakers, key=lambda speaker: -speaker.talk_time_percent)
    has_speakers = bool(speakers) and speakers_state.available
    speaker_timeline, speaker_overview = _render_playback_speaker_timeline(speakers_state, duration_seconds=playback.duration_seconds, speaker_palette=speaker_palette)
    listen_rows = ''.join(
        f'<label class="playback-listen-row {"speaker-color-" + str(speaker_palette.get(speaker.speaker_key, 0))}" data-speaker-key="{escape(speaker.speaker_key)}">'
        f'<span class="speaker-manager-dot" aria-hidden="true"></span><span class="speaker-manager-name">{escape(_speaker_display_label(speaker.label))}</span>'
        f'<input type="checkbox" data-listen-speaker="{escape(speaker.speaker_key)}" aria-label="{escape(t("Слушать: {speaker}", "Listen: {speaker}", speaker=_speaker_display_label(speaker.label)))}"></label>'
        for speaker in speakers
    )
    speed_items = ''.join(
        f'<button type="button" role="menuitemradio" aria-checked="{str(speed == 1).lower()}" data-playback-speed-option="{speed:g}">{speed:g}</button>'
        for speed in playback.speed_options
    )
    avatars = ''.join(
        f'<button type="button" class="playback-avatar speaker-color-{speaker_palette.get(speaker.speaker_key, 0)}" '
        f'data-playback-avatar="{escape(speaker.speaker_key)}" data-speaker-key="{escape(speaker.speaker_key)}" '
        f'aria-label="{escape(t("Следующая реплика: {speaker}", "Next turn: {speaker}", speaker=_speaker_display_label(speaker.label)))}" title="{escape(_speaker_display_label(speaker.label))}">'
        f'<span data-speaker-initials aria-hidden="true">{escape(_speaker_display_label(speaker.label)[:1].upper())}</span></button>'
        for speaker in speakers
    )
    listen_speakers_label = escape(t("Слушать спикеров", "Filter speakers"))
    shortcuts_label = escape(t("Горячие клавиши плеера", "Player shortcuts"))
    speed_label = escape(t("Скорость воспроизведения", "Playback speed"))
    close_label = escape(t("Закрыть", "Close"))
    return f"""
      <section class="playback-bar detail-playback" data-playback-shell data-playback-state="available" data-playback-reason="{escape(playback.reason_code)}" data-source-mode="{escape(playback.source_mode)}" {comment_attrs} aria-label="{escape(t("Воспроизведение записи", "Audio playback"))}" aria-describedby="playback-live-status">
        <audio class="playback-audio" data-playback-player preload="metadata" controls src="{escape(playback_path)}"></audio>
        <div class="speaker-timeline-resize-row" hidden>
          <div class="speaker-timeline-resize" data-speaker-timeline-resize role="separator" aria-orientation="horizontal" aria-controls="speaker-timeline" aria-label="{escape(t("Изменить высоту дорожек спикеров", "Resize speaker tracks height"))}" aria-valuemin="48" aria-valuemax="120" aria-valuenow="120" tabindex="0"></div>
        </div>
        <div class="playback-toolbar">
          <div class="playback-tools">
            <button type="button" class="playback-round" data-playback-timeline-toggle aria-expanded="false" aria-controls="speaker-timeline" aria-label="{escape(t("Показать дорожки", "Show speaker tracks"))}" title="{escape(t("Показать или скрыть дорожки", "Show or hide speaker tracks"))}"{' disabled' if not has_speakers else ''}>{_ui_icon("timeline")}</button>
            <span class="playback-divider" aria-hidden="true"></span>
            <div class="playback-menu-anchor"{' hidden' if len(speakers) <= 1 else ''}>
              <button type="button" class="playback-round" data-playback-listen-toggle aria-expanded="false" aria-controls="playback-listen-menu" aria-label="{listen_speakers_label}" title="{listen_speakers_label}">{_ui_icon("audio")}<span data-listen-count class="playback-listen-count" hidden></span></button>
              <div id="playback-listen-menu" class="playback-menu playback-listen-menu" data-playback-listen-menu role="group" aria-label="{listen_speakers_label}" hidden>
                <label class="playback-listen-row"><span>{escape(t("Все спикеры", "All speakers"))}</span><input type="checkbox" data-listen-all checked></label>
                {listen_rows}
              </div>
            </div>
            <button type="button" class="playback-round" data-playback-comment aria-label="{escape(t("Комментарии", "Comments"))}" title="{escape(t("Комментарий", "Comment"))}"{' hidden' if not comments_available else ''}>{_ui_icon("comment")}</button>
            {speaker_manager}
            <button type="button" class="playback-round" data-detail-find-open aria-label="{escape(t("Найти в расшифровке", "Search transcript"))}" title="{escape(t("Найти в расшифровке (⌘F)", "Search transcript (⌘F)"))}">{_ui_icon("search")}</button>
            <button type="button" class="playback-round" data-playback-shortcuts-open aria-haspopup="dialog" aria-label="{shortcuts_label}" title="{shortcuts_label}">{_ui_icon("keyboard")}</button>
          </div>
          <div class="playback-controls" aria-label="{escape(t("Управление воспроизведением", "Playback controls"))}">
            <button type="button" class="playback-round" data-playback-skip="-15" aria-label="{escape(t("Назад на 15 секунд", "Back 15 seconds"))}" title="{escape(t("Назад на 15 секунд (←)", "Back 15 seconds (←)"))}">{_ui_icon("back-15")}</button>
            <button type="button" class="playback-round primary-play" data-playback-toggle aria-label="{escape(t("Воспроизвести", "Play"))}" title="{escape(t("Воспроизвести / пауза (Пробел)", "Play / Pause (Space)"))}"><span data-playback-play-icon>{_ui_icon("play")}</span><span data-playback-pause-icon hidden>{_ui_icon("pause")}</span></button>
            <button type="button" class="playback-round" data-playback-skip="15" aria-label="{escape(t("Вперед на 15 секунд", "Forward 15 seconds"))}" title="{escape(t("Вперед на 15 секунд (→)", "Forward 15 seconds (→)"))}">{_ui_icon("forward-15")}</button>
            <button type="button" class="playback-round" data-playback-next aria-label="{escape(t("Следующая реплика", "Next turn"))}" title="{escape(t("Следующая реплика (Shift+→)", "Next turn (Shift+→)"))}"{' disabled' if not has_speakers else ''}>{_ui_icon("skip-next")}</button>
            <div class="playback-menu-anchor">
              <button type="button" class="playback-speed" data-playback-speed-toggle aria-label="{speed_label}" aria-haspopup="menu" aria-expanded="false" aria-controls="playback-speed-menu">1×</button>
              <div id="playback-speed-menu" class="playback-menu playback-speed-menu" data-playback-speed-menu role="menu" aria-label="{speed_label}" hidden>{speed_items}</div>
            </div>
          </div>
          <div class="playback-speaker-carousel" data-playback-carousel{' hidden' if not has_speakers else ''}>
            <span class="playback-active-speaker" data-playback-active-speaker aria-hidden="true">{_ui_icon("audio")}</span>
            <button type="button" class="playback-round" data-avatar-scroll="-1" aria-label="{escape(t("Предыдущие спикеры", "Previous speakers"))}" disabled>{_ui_icon("chevron-left")}</button>
            <div class="playback-avatars" data-playback-avatars>{avatars}</div>
            <button type="button" class="playback-round" data-avatar-scroll="1" aria-label="{escape(t("Следующие спикеры", "Next speakers"))}" disabled>{_ui_icon("chevron-right")}</button>
          </div>
        </div>
        <p class="playback-error" data-playback-error role="status" aria-live="polite" hidden>{escape(t("Воспроизведение временно недоступно.", "Playback is temporarily unavailable."))}</p>
        <div class="playback-progress-row">
          <span class="playback-time" data-playback-current>00:00</span>
          <span class="timeline-scale playback-scale">
            <input class="playback-progress" data-playback-progress type="range" min="0" max="{playback.duration_seconds}" step="0.01" value="0" aria-label="{escape(t("Позиция записи", "Playback position"))}">
            <span class="playback-range-track" aria-hidden="true"><span class="playback-speaker-overview">{speaker_overview}</span><span class="playback-range-thumb"></span></span>
          </span>
          <span class="playback-time" data-playback-duration>{_timecode(playback.duration_seconds)}</span>
        </div>
        {speaker_timeline}
        <dialog class="playback-interval-dialog" data-timeline-interval-dialog aria-label="{escape(t("Интервалы речи", "Speech intervals"))}">
          <form method="dialog"><button class="button quiet" type="submit" autofocus>{close_label}</button></form>
          <div data-timeline-interval-list></div>
        </dialog>
        <dialog class="playback-shortcuts-dialog" data-playback-shortcuts-dialog aria-labelledby="playback-shortcuts-title">
          <h2 id="playback-shortcuts-title">{shortcuts_label}</h2>
          <dl class="playback-shortcuts-list">
            <dt><kbd>{escape(t("Пробел", "Space"))}</kbd></dt><dd>{escape(t("Воспроизвести или поставить на паузу", "Play or pause"))}</dd>
            <dt><kbd>←</kbd></dt><dd>{escape(t("Назад на 15 секунд", "Back 15 seconds"))}</dd>
            <dt><kbd>→</kbd></dt><dd>{escape(t("Вперед на 15 секунд", "Forward 15 seconds"))}</dd>
            <dt><kbd>Shift</kbd> + <kbd>←</kbd></dt><dd>{escape(t("К предыдущей реплике", "Previous speaker turn"))}</dd>
            <dt><kbd>Shift</kbd> + <kbd>→</kbd></dt><dd>{escape(t("К следующей реплике", "Next speaker turn"))}</dd>
          </dl>
          <p class="playback-shortcuts-note">{escape(t("Клавиши не работают, пока курсор в поле ввода или открыто меню.", "Shortcuts are inactive while typing in a field or while a menu is open."))}</p>
          <form method="dialog" class="dialog-actions"><button class="button primary" type="submit" autofocus>{close_label}</button></form>
        </dialog>
        <span class="sr-only" data-playback-listen-status role="status"></span>
      </section>
    """


def _render_playback_speaker_timeline(
    speakers_state: SpeakerReviewState,
    *,
    duration_seconds: int,
    speaker_palette: dict[str, int],
) -> tuple[str, str]:
    if not speakers_state.available or not speakers_state.speakers:
        return '<div id="speaker-timeline" class="speaker-timeline" data-speaker-timeline data-speaker-timeline-count="0"></div>', ""
    duration = max(1, duration_seconds)
    lanes = []
    overview = []
    turns = speakers_state.turns
    turn_sources = {(turn.speaker_key, round(turn.start_seconds, 3)): " ".join(turn.source_segment_ids) for turn in turns}
    for speaker in sorted(speakers_state.speakers, key=lambda speaker: -speaker.talk_time_percent):
        speaker_label = _speaker_display_label(speaker.label)
        color_class = f"speaker-color-{speaker_palette.get(speaker.speaker_key, 0)}"
        segments = []
        for segment in speaker.segments:
            start = max(0.0, float(segment.start_seconds))
            end = min(float(duration), max(start, float(segment.end_seconds)))
            if end <= start:
                continue
            left = min(100.0, max(0.0, start / duration * 100))
            width = min(100.0 - left, (end - start) / duration * 100)
            overview.append(
                f'<span class="playback-speaker-interval {color_class}" data-speaker-key="{escape(speaker.speaker_key)}" '
                f'style="left:{left:.6f}%;width:{width:.6f}%"></span>'
            )
            source_ids = turn_sources.get((speaker.speaker_key, round(start, 3)), "")
            segment_label = f"{speaker_label} {_timecode(int(start))}-{_timecode(int(end))}"
            segments.append(
                f'<span class="timeline-segment" data-lane-segment data-start-seconds="{start:.3f}" data-end-seconds="{end:.3f}" data-source-segments="{escape(source_ids)}" title="{escape(segment_label)}" '
                f'aria-label="{escape(segment_label)}" aria-hidden="true" style="left:{left:.6f}%;width:{width:.6f}%"></span>'
            )
        interval_button = (
            f'<button type="button" class="timeline-intervals" data-timeline-intervals '
            f'aria-haspopup="dialog" aria-label="{escape(t("Интервалы речи: {speaker}", "Speech intervals: {speaker}", speaker=speaker_label))}">{escape(t("Интервалы", "Intervals"))}</button>'
            if segments else ""
        )
        lanes.append(f"""
            <div class="timeline-lane {color_class}" data-speaker-lane="{escape(speaker.speaker_key)}" data-speaker-key="{escape(speaker.speaker_key)}">
              <span class="timeline-avatar" aria-hidden="true" data-speaker-initials>{escape(speaker_label[:1].upper())}</span>
              <span class="timeline-speaker" title="{escape(speaker_label)}"><span class="timeline-label">{escape(speaker_label)}</span>{interval_button}</span>
              <span class="timeline-scale lane-scale"><span class="timeline-track" data-timeline-track role="group" tabindex="0" aria-label="{escape(t("Дорожка {speaker}: стрелки перемещают позицию", "{speaker} track: use arrow keys to seek", speaker=speaker_label))}">{"".join(segments)}<span class="timeline-playhead" data-timeline-playhead aria-hidden="true"></span></span></span>
              <span class="timeline-share" title="{escape(speakers_state.talk_time_label)}">{speaker.talk_time_percent}%</span>
            </div>
        """)
    return f"""
      <div class="speaker-timeline-shell is-collapsed" data-speaker-timeline-shell inert>
        <div id="speaker-timeline" class="speaker-timeline" data-speaker-timeline data-speaker-timeline-count="{len(lanes)}" data-speaker-timeline-default-height="120">{"".join(lanes)}</div>
      </div>
    """, "".join(overview)


def _render_speaker_manager(
    review: MeetingReviewResponse,
    *,
    embedded: bool,
    csrf_token: str | None,
    speaker_palette: dict[str, int],
    shared_workspace_id: UUID | None = None,
) -> str:
    if not review.speakers.available:
        return ""
    confirmed_count = sum(speaker.confirmed for speaker in review.speakers.speakers)
    markers = "".join(
        f'<span class="speaker-manager-marker speaker-color-{speaker_palette.get(speaker.speaker_key, 0)}"></span>'
        for speaker in [item for item in review.speakers.speakers if item.confirmed][:4]
    )
    rows = []
    for speaker in review.speakers.speakers:
        speaker_label = _speaker_display_label(speaker.label)
        color_class = f"speaker-color-{speaker_palette.get(speaker.speaker_key, 0)}"
        editor = ""
        action = ""
        if review.speakers.can_rename and speaker.can_rename:
            form_id = f"speaker-manager-form-{speaker.speaker_key}"
            action = f'<button class="speaker-manager-edit" type="button" data-speaker-name-open aria-expanded="false" aria-controls="{escape(form_id)}">{escape(t("Изменить", "Edit"))}</button>'
            editor = _render_speaker_name_form(
                review,
                speaker,
                embedded=embedded,
                csrf_token=csrf_token,
                shared_workspace_id=shared_workspace_id,
                form_id=form_id,
                extra_class="speaker-manager-form",
                hidden=True,
            )
        rows.append(
            f"""
              <div class="speaker-manager-row {color_class}" data-speaker-key="{escape(speaker.speaker_key)}">
                <span class="speaker-manager-dot" aria-hidden="true"></span>
                <span class="speaker-manager-name" title="{escape(speaker_label)}">{escape(speaker_label)}</span>
                <span class="speaker-manager-share" aria-label="{escape(review.speakers.talk_time_label)}: {speaker.talk_time_percent}%">{speaker.talk_time_percent}%</span>
                {action}
                {editor}
              </div>
            """
        )
    return f"""
      <div class="speaker-manager" data-speaker-manager>
        <button class="speaker-manager-trigger" type="button" data-speaker-manager-toggle aria-expanded="false" aria-controls="speaker-manager-popover">
          {_ui_icon("users-round")}<span class="sr-only">{escape(t("Спикеры · {count}", "Speakers · {count}", count=confirmed_count))}</span><span class="speaker-manager-markers sr-only" aria-hidden="true">{markers}</span>
        </button>
        <div id="speaker-manager-popover" class="speaker-manager-popover" hidden>{"".join(rows)}</div>
      </div>
    """


def _render_speaker_lanes(
    review: MeetingReviewResponse,
    *,
    embedded: bool = False,
    csrf_token: str | None = None,
    shared_workspace_id: UUID | None = None,
) -> str:
    if not review.speakers.available:
        return f'<div class="muted">{escape(_ui_text("Speaker lanes are reserved until diarization is available."))}</div>'
    lanes = []
    for speaker in review.speakers.speakers:
        speaker_label = _speaker_display_label(speaker.label)
        editor = ""
        if review.speakers.can_rename and speaker.can_rename and not review.playback.can_play:
            editor = _render_speaker_name_form(
                review,
                speaker,
                embedded=embedded,
                csrf_token=csrf_token,
                shared_workspace_id=shared_workspace_id,
                form_id=f"speaker-name-form-{speaker.speaker_key}",
            )
        lanes.append(
            f"""
        <div class="speaker-lane">
          <div class="row-meta" data-speaker-key="{escape(speaker.speaker_key)}"><strong>{escape(speaker_label)}</strong><span>{speaker.talk_time_percent}%</span></div>
          <div class="lane-track"><div class="lane-fill" style="width:{speaker.talk_time_percent}%"></div></div>
          {editor}
        </div>
        """
        )
    return "\n".join(lanes)


def _render_speaker_name_form(
    review: MeetingReviewResponse,
    speaker: SpeakerLane,
    *,
    embedded: bool,
    csrf_token: str | None,
    form_id: str,
    extra_class: str = "",
    hidden: bool = False,
    shared_workspace_id: UUID | None = None,
) -> str:
    speaker_label = _speaker_display_label(speaker.label)
    csrf = (
        f'<input type="hidden" name="csrf_token" value="{escape(csrf_token)}">'
        if csrf_token
        else ""
    )
    cancel = (
        f'<button type="button" class="quiet" data-speaker-name-cancel>{escape(t("Отмена", "Cancel"))}</button>'
        if hidden
        else ""
    )
    shared_query = f"?workspace_id={shared_workspace_id}" if shared_workspace_id else ""
    return f"""
      <form id="{escape(form_id)}" class="speaker-name-form {escape(extra_class)}" data-speaker-name-form data-speaker-key="{escape(speaker.speaker_key)}" method="post" action="{_base_path(embedded)}/{review.meeting.meeting_id}/speakers/{escape(speaker.speaker_key)}{shared_query}"{" hidden" if hidden else ""}>
        {csrf}
        <label class="sr-only" for="speaker-name-{escape(speaker.speaker_key)}">{escape(t("Имя для {speaker}", "Name for {speaker}", speaker=speaker_label))}</label>
        <input id="speaker-name-{escape(speaker.speaker_key)}" name="display_name" value="{escape(speaker.display_name or "")}" placeholder="{escape(t("Имя спикера", "Speaker name"))}" maxlength="80" autocomplete="off">
        <button type="submit" class="quiet">{escape(t("Сохранить", "Save"))}</button>
        {cancel}
        <span class="speaker-name-error" data-speaker-name-error role="status" aria-live="polite" hidden>{escape(t("Не удалось сохранить имя. Проверьте имя и попробуйте еще раз.", "Could not save name. Check the input and try again."))}</span>
      </form>
    """


def _render_revision_status(review: MeetingReviewResponse) -> str:
    media_revision_id = escape(str(review.provenance.media_revision_id or ""))
    local_media_revision_id = escape(review.provenance.local_media_revision_id or "")
    label = escape(_ui_text(review.meeting.status_label))
    reason = escape(
        _ui_text(review.processing.reason_label or review.processing.reason_code)
        or t("Текущая версия записи", "Current recording version")
    )
    return f"""
      <section class="revision-status" aria-label="{escape(t("Статус версии записи", "Recording version status"))}" data-media-revision-id="{media_revision_id}" data-local-media-revision-id="{local_media_revision_id}">
        <span class="chip {escape(review.meeting.status)}">{label}</span>
        <span class="row-meta"><span>{escape(t("Версия записи", "Recording version"))}</span><span>{reason}</span></span>
      </section>
    """


def _render_full_protocol(document, *, source_destination_available: bool, base_heading_level: int = 3, source_targets: frozenset[tuple[str, str]] = frozenset(), public_sources: bool = False, result_view_proofs: Mapping[str, str] | None = None) -> str:
    proofs = result_view_proofs or {}
    doc_lang = document.get("output_language") if isinstance(document, dict) else None
    lang = protocol_display_lang(doc_lang, fallback_locale=current_ui_locale())
    is_en = lang == "en"

    def render_row(row, key):
        item = OutcomeItemView(
            category="summary", sequence=0, text=protocol_row_text(row),
            truth_label="supported",
            source_refs=[OutcomeSourceReferenceView(
                **ref, seekable=(str(ref["processing_result_id"]), str(ref["transcript_segment_id"])) in source_targets,
            ) for ref in row.get("source_refs", [])],
        )
        rendered = _render_outcome_item(
            item, source_destination_available=source_destination_available,
            result_view_proof=proofs.get(key),
        )
        if public_sources:
            rendered += " ".join(f'<a class="notes-source-link" href="#recording?position_ms={int(ref["start_ms"])}" data-public-seek="{int(ref["start_ms"])}">{escape(str(ref["time"]))}</a>' for ref in row.get("sources", []))
        return rendered

    heading = base_heading_level
    blocks = []
    for key, title, empty, rows in protocol_sections(document, language=lang):
        body = "".join(render_row(row, f"protocol:{key}:{index}") for index, row in enumerate(rows))
        if key == "action_items" and rows:
            caption = "Meeting action items" if is_en else "Задачи встречи"
            headers = ("Task", "Owner", "Due date") if is_en else ("Задача", "Ответственный", "Срок")
            owner_prefix = "Owner: " if is_en else "Ответственный: "
            due_prefix = "Due date: " if is_en else "Срок: "
            owner_fallback = "Unassigned" if is_en else "Не назначен"
            due_fallback = "Not specified" if is_en else "Не указан"
            # Explicit table roles preserve semantics when narrow layouts stack cells (including WebKit).
            body = f'<table class="notes-action-table" role="table"><caption class="sr-only">{caption}</caption><thead role="rowgroup"><tr role="row">'
            body += ''.join(f'<th role="columnheader" scope="col">{name}</th>' for name in headers)
            body += '</tr></thead><tbody role="rowgroup">'
            for index, row in enumerate(rows):
                body += (f'<tr role="row"><td role="cell">{render_row(row, f"protocol:{key}:{index}")}</td>'
                         f'<td role="cell"><span class="notes-task-label" aria-hidden="true">{owner_prefix}</span>'
                         f'{escape(row["owner_text"] or owner_fallback)}</td>'
                         f'<td role="cell"><span class="notes-task-label" aria-hidden="true">{due_prefix}</span>'
                         f'{escape(row["due_date_text"] or due_fallback)}</td></tr>')
            body += '</tbody></table>'
        elif not rows:
            body = f'<p class="muted">{escape(empty)}</p>'
        blocks.append(f'<section class="notes-section"><h{heading}>{escape(title)}</h{heading}>{body}</section>')
    topics = []
    for topic_index, topic in enumerate(document["topics"]):
        body = ""
        for key, title, rows in protocol_topic_parts(topic, language=lang):
            body += (f'<section class="notes-topic-part"><h{heading + 2}>{title}</h{heading + 2}>'
                     + ''.join(render_row(row, f"protocol:topic:{topic_index}:{key}:{index}") for index, row in enumerate(rows)) + '</section>')
        topics.append(
            f'<details class="notes-topic"><summary><h{heading + 1}>{escape(topic["title"])}</h{heading + 1}>'
            f'</summary><div class="notes-topic-content">{body}</div></details>'
        )
    discussions_heading = "Key discussions" if is_en else "Ключевые обсуждения"
    discussions_empty = "No discussion topics recorded." if is_en else "Темы обсуждений не зафиксированы."
    blocks.append(
        f'<section class="notes-section"><h{heading}>{discussions_heading}</h{heading}>'
        + (''.join(topics) or f'<p class="muted">{discussions_empty}</p>') + '</section>'
    )
    if document["notes"]:
        notes_heading = "Notes" if is_en else "Примечания"
        blocks.append(
            f'<details class="notes-section notes-protocol-notes"><summary><h{heading}>{notes_heading}</h{heading}>'
            '</summary>' + ''.join(render_row(row, f"protocol:notes:{index}") for index, row in enumerate(document["notes"])) + '</details>'
        )
    return '<div class="notes-full-protocol">' + ''.join(blocks) + '</div>'


def _render_notes_outcomes(
    review: MeetingReviewResponse, *, result_view_proofs: Mapping[str, str] | None = None,
) -> str:
    if review.notes_action_truth.protocol is not None:
        return _render_full_protocol(
            review.notes_action_truth.protocol,
            result_view_proofs=result_view_proofs,
            source_targets=frozenset(
                (str(segment.processing_result_id), segment.segment_id)
                for segment in review.transcript.segments
            ) | frozenset(
                (str(turn.processing_result_id), segment_id)
                for turn in review.transcript.speaker_turns for segment_id in turn.source_segment_ids
            ),
            source_destination_available=review.transcript.available and bool(
                review.playback.can_play or review.transcript.speaker_turns or review.transcript.segments
            ),
        )
    ordered = ordered_outcome_sections(review)
    primary, secondary = ordered[:4], ordered[4:]
    aggregate_states = {"processing", "blocked", "unavailable", "deferred", "unsafe"}
    aggregate_candidates = [
        state for _, _, state in primary + secondary if state.state in aggregate_states
    ]
    priority = {"blocked": 0, "unsafe": 1, "processing": 2, "deferred": 3, "unavailable": 4}
    aggregate = min(
        aggregate_candidates,
        key=lambda state: priority.get(state.state, len(priority)),
        default=None,
    )
    fully_empty = aggregate is None and all(
        state.state in {"not_found", "not_inferable"} and not any(
            item.text for item in state.items
        )
        for _, _, state in primary + secondary
    )
    if fully_empty:
        primary = []
        secondary = []
    else:
        hidden_empty_states = aggregate_states | {"not_found", "not_inferable"}
        primary = [
            row
            for row in primary
            if row[2].state not in hidden_empty_states or bool(row[2].items)
        ]
        secondary = [
            row
            for row in secondary
            if row[2].state not in hidden_empty_states or bool(row[2].items)
        ]
    source_destination_available = review.transcript.available and (
        review.playback.can_play
        or bool(review.transcript.speaker_turns or review.transcript.segments)
    )
    primary_rows = "".join(
        _render_notes_outcome_row(
            category,
            title,
            state,
            result_view_proofs=result_view_proofs,
            source_destination_available=source_destination_available,
        )
        for category, title, state in primary
    )
    secondary_rows = "".join(
        _render_notes_outcome_row(
            category,
            title,
            state,
            result_view_proofs=result_view_proofs,
            source_destination_available=source_destination_available,
        )
        for category, title, state in secondary
    )
    source = escape(_notes_source_label(review.notes_action_truth.source_basis))
    source_basis = escape(review.notes_action_truth.source_basis)
    secondary_count = sum(
        state.state == "available" and any(item.text for item in state.items)
        for _, _, state in secondary
    )
    secondary_label = t("Дополнительные разделы", "Additional sections")
    secondary_aria = escape(secondary_label)
    if secondary_count:
        secondary_label += f" ({secondary_count})"
    aggregate_html = ""
    if fully_empty:
        aggregate_html = (
            '<div class="notes-aggregate-state" data-outcome-state="empty" role="status">'
            f'<strong>{escape(t("Полезных итогов не найдено", "No actionable notes found"))}</strong>'
            f'<p>{escape(t("В разговоре нет достаточно подтвержденных решений, действий или других результатов для выбранного формата.", "This conversation does not contain enough confirmed decisions, action items, or findings for the selected template."))}</p>'
            "</div>"
        )
    elif aggregate is not None:
        reason = _ui_text(aggregate.reason)
        label = (
            t("Итоги готовятся", "Preparing AI Notes")
            if aggregate.state == "processing"
            else _ui_text(aggregate.label)
        )
        aggregate_html = (
            f'<div class="notes-aggregate-state" data-outcome-state="{escape(aggregate.state)}" '
            'role="status">'
            f"<strong>{escape(label)}</strong>"
            + (f"<p>{escape(reason)}</p>" if reason else "")
            + "</div>"
        )
    secondary_html = (
        f"""
        <details class="notes-more" open>
          <summary>{escape(secondary_label)}</summary>
          <div class="notes-outcomes notes-secondary-outcomes" aria-label="{secondary_aria}">
            {secondary_rows}
          </div>
        </details>
        """
        if secondary_rows
        else ""
    )
    return f"""
      <section class="notes" data-outcome-source-basis="{source_basis}" aria-labelledby="meeting-outcomes-title">
        <div class="notes-header">
          <div class="notes-header-copy">
            <h3 id="meeting-outcomes-title" class="sr-only">{escape(t("Итоги встречи", "Meeting AI Notes"))}</h3>
            {f'<p class="notes-source-line">{escape(t("Источник:", "Source:"))} {source}</p>' if source_basis != "stored_output" else ''}
          </div>
        </div>
        {aggregate_html}
        <div class="notes-outcomes notes-primary-outcomes">
          {primary_rows}
        </div>
        {secondary_html}
      </section>
    """


def _render_notes_outcome_row(
    category: str,
    title: str,
    state: NotesActionCategoryState,
    *,
    source_destination_available: bool,
    result_view_proofs: Mapping[str, str] | None = None,
) -> str:
    proofs = result_view_proofs or {}
    state_name = escape(state.state)
    item_html = (
        "".join(
            _render_outcome_item(
                item,
                source_destination_available=source_destination_available,
                result_view_proof=proofs.get(f"outcome:{category}:{index}"),
            )
            for index, item in enumerate(rendered_outcome_items(state))
        )
    )
    items = f'<div class="notes-items">{item_html}</div>' if item_html else ""
    state_reason = "" if state.state == "available" else _ui_text(state.reason)
    state_html = (
        f'<span class="notes-state-label">{escape(_ui_text(state.label))}</span>'
        if state.state != "available"
        else ""
    )
    reason_html = f'<p class="notes-state-copy">{escape(state_reason)}</p>' if state_reason else ""
    return f"""
      <section class="notes-outcome-row notes-section" data-outcome-category="{escape(category)}" data-outcome-state="{state_name}">
        <div class="notes-section-header">
          <div class="notes-section-title">
            <h4>{escape(_notes_title(title))}</h4>
            {reason_html}
          </div>
          {state_html}
        </div>
        {items}
      </section>
    """


def _render_outcome_item(
    item, *, source_destination_available: bool, result_view_proof: str | None = None,
) -> str:
    text = escape(item.text or "")
    if not text:
        return ""
    owner = escape((item.owner_text or "").strip())
    due_date = escape((item.due_date_text or "").strip())
    metadata = []
    if owner:
        metadata.append(f'<span class="notes-item-meta">{escape(t("Ответственный:", "Owner:"))} {owner}</span>')
    if due_date:
        metadata.append(f'<span class="notes-item-meta">{escape(t("Срок:", "Due date:"))} {due_date}</span>')

    truth_label = getattr(item, "truth_label", "")
    truth_copy = {
        "supported": t("Подтверждено расшифровкой", "Confirmed by transcript"),
        "not_found": t("Не найдено", "Not found"),
        "not_inferable": t("Не удалось определить", "Could not determine"),
        "unsafe": t("Нужна проверка", "Needs review"),
        "blocked": t("Заблокировано", "Blocked"),
    }.get(truth_label, _ui_text(truth_label))
    if truth_copy and truth_label != "supported":
        metadata.append(
            f'<span class="notes-item-meta notes-item-truth" data-outcome-truth-label="{escape(truth_label)}">{escape(truth_copy)}</span>'
        )

    source_controls = []
    for ref in item.source_refs:
        if not source_destination_available or not ref.seekable or ref.start_seconds is None:
            continue
        seconds = escape(str(ref.start_seconds))
        timestamp = _timecode(int(ref.start_seconds))
        source_label = t("Источник: {time}", "Source: {time}", time=timestamp)
        segment_id = escape(str(ref.transcript_segment_id or ""))
        source_controls.append(
            f'<button type="button" class="notes-source-link" data-seek-seconds="{seconds}" '
            f'data-source-segment="{segment_id}" '
            f'data-source-label="{escape(source_label)}" '
            f'aria-label="{escape(t("Открыть источник {time} в расшифровке", "Jump to source {time} in transcript", time=timestamp))}">{escape(timestamp)}</button>'
        )
    if source_controls:
        overflow_count = len(source_controls) - 1
        overflow_html = (
            f'<details class="notes-source-more"><summary aria-label="{escape(t("Другие источники: {count}", "More sources: {count}", count=overflow_count))}">'
            f'{escape(t("Еще {count}", "+{count} more", count=overflow_count))}</summary><div class="notes-source-list">'
            f"{''.join(source_controls[1:])}</div></details>"
            if overflow_count
            else ""
        )
        source_html = (
            f' <div class="notes-item-sources"><span class="notes-source-label">{escape(t("Источник:", "Source:"))}</span>'
            + source_controls[0]
            + overflow_html
            + "</div>"
        )
    else:
        source_html = ""
    metadata_html = (
        f'<div class="notes-item-meta-row">{"".join(metadata)}</div>' if metadata else ""
    )
    proof_attribute = _result_view_proof_attribute(result_view_proof) if item.text.strip() else ""
    return (
        f'<article class="outcome-item" data-outcome-truth-label="{escape(truth_label)}">'
        f'<p class="outcome-item-text"{proof_attribute}>{text}</p>{source_html}{metadata_html}</article>'
    )


def _empty_title(review: MeetingReviewResponse) -> str:
    if review.transcript.degraded_reason == "diarization_pending":
        return t("Спикеры еще определяются", "Identifying speakers")
    if review.processing.state in {"processing", "submitted"}:
        return t("Расшифровка готовится", "Preparing transcript")
    if review.processing.state == "failed":
        return t("Обработка остановилась", "Processing stopped")
    if review.processing.state == "blocked":
        return t("Обработка требует проверки", "Processing needs review")
    return t("Расшифровка недоступна", "Transcript unavailable")


def _empty_body(review: MeetingReviewResponse) -> str:
    if review.transcript.degraded_reason == "diarization_pending":
        return t(
            "Расшифровка появится, когда мы определим, кто говорит. Промежуточный текст не показываем.",
            "The transcript will appear once speakers are identified. Unverified draft text is not shown.",
        )
    if review.processing.reason_label:
        return _ui_text(review.processing.reason_label)
    if review.processing.state in {"processing", "submitted"}:
        return t(
            "Мы показываем только подтвержденные данные и не создаем фальшивый текст.",
            "We only show verified results and never generate placeholder text.",
        )
    return t("Проверьте статус обработки позже.", "Check processing status again later.")


def _timecode(seconds: int) -> str:
    minutes, second = divmod(max(0, seconds), 60)
    return f"{minutes:02d}:{second:02d}"


def render_public_meeting_reader(*, projection, playback_url=None, continue_url, native_url, source_changed=False, authenticated=False, embedded=False):
    if isinstance(projection["occurred_at"], str):
        projection = {**projection, "occurred_at":datetime.fromisoformat(projection["occurred_at"])}
    turns = [TranscriptSpeakerTurnView(
        turn_id=f"turn-{index}", sequence=index, start_seconds=turn["start_ms"] / 1000,
        end_seconds=turn["end_ms"] / 1000, timestamp_label=turn["time"],
        speaker_label=turn["speaker"], speaker_key=turn["speaker_key"], text=turn["text"],
        source_role="unknown", seekable=False,
    ) for index, turn in enumerate(projection.get("transcript", []))]
    speakers = SpeakerReviewState(
        available=bool(projection.get("speakers")), assignment_state="available", turns=turns,
        speakers=[SpeakerLane(**row, can_rename=False) for row in projection.get("speakers", [])],
    )
    palette = _speaker_palette(speakers)
    playback_html = _render_available_playback(
        playback=PlaybackReviewState(available=True, duration_seconds=projection["duration_seconds"]),
        speakers_state=speakers, speaker_palette=palette, playback_path=playback_url,
    ) if projection.get("playback_available") and playback_url else None
    transcript_html = _render_transcript(turns, palette, public=True)
    return _page_shell(
        projection["meeting_label"], embedded=embedded,
        page_template="cabinet/pages/public_reader_shell.html",
        content_template="cabinet/pages/shared_meeting_reader.html",
        meeting=projection, meeting_duration=cabinet_view_models.format_duration(projection["duration_seconds"]), full_meeting="transcript" in projection, summary_sections=_localized_shared_summary_sections(projection["summary_sections"]),
        protocol_html=_render_full_protocol(projection["protocol"], source_destination_available=False,
                                          base_heading_level=2, public_sources="transcript" in projection) if projection.get("protocol") else None,
        playback_html=trusted_component_html(playback_html or "", source="public_reader.playback"), transcript_html=trusted_component_html(transcript_html, source="public_reader.transcript"),
        continue_url=continue_url, native_url=native_url,
        source_changed=source_changed, authenticated=authenticated,
    )
