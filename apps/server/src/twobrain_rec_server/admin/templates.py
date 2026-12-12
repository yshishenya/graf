from __future__ import annotations

from typing import Any

from fastapi import Request
from jinja2 import Environment
from starlette.responses import HTMLResponse

from twobrain_rec_server.admin.presentation import (
    AUDIT_OBJECT_CHOICES,
    AUDIT_OUTCOME_CHOICES,
    DELETION_FILTER_CODES,
    DELETION_REASON_CHOICES,
    ERROR_TEXT,
    FILE_TYPE_CODES,
    INVITATION_PROVIDER_CHOICES,
    LABELS,
    MEMBERSHIP_REASON_CHOICES,
    METRIC_FAMILY_CODES,
    NOTICE_TEXT,
    PROCESSING_FILTER_CODES,
    admin_label,
    format_bytes,
    format_duration,
    format_minutes,
    name_or_id,
    outcome_counts_text,
    reason_label,
)
from twobrain_rec_server.auth.context import AuthenticatedPrincipal
from twobrain_rec_server.auth.csrf import CSRF_FORM_FIELD_NAME, issue_csrf_token
from twobrain_rec_server.cabinet.templates import CABINET_STATIC_URL, cabinet_static_asset_url
from twobrain_rec_server.cabinet.user_time import (
    display_timezone_name,
    format_user_datetime,
    time_reload_allowed,
    user_time_element,
    viewer_time_context,
)
from twobrain_rec_server.product_analytics.browser_context import (
    build_request_browser_provider_context,
)
from twobrain_rec_server.public.templates import public_static_asset_url
from twobrain_rec_server.templates import (
    html_response,
    package_path,
    render_template_from,
    template_environment,
)

ADMIN_STATIC_URL = "/static/admin"
ROLE_LABELS = {"owner": "Владелец", "admin": "Администратор", "member": "Участник"}
STATUS_LABELS = {
    "active": "Активен",
    "inactive": "Неактивен",
    "blocked": "Заблокирован",
    "revoked": "Отозван",
    "pending": "Ожидает принятия",
    "completed": "Принято",
    "expired": "Срок истек",
}


def admin_template_dir() -> str:
    return package_path("twobrain_rec_server.admin", "templates")


def admin_static_dir() -> str:
    return package_path("twobrain_rec_server.admin", "static", "admin")


def get_admin_templates() -> Environment:
    return template_environment(admin_template_dir())


def render_template(template_name: str, **context: Any) -> str:
    request = context.get("request")
    principal = context.get("principal")
    context.setdefault("csrf_field_name", CSRF_FORM_FIELD_NAME)
    context.setdefault("csrf_token", _csrf_token_for_principal(request, principal))
    context.setdefault("flash", flash_from_request(request))
    return render_template_from(
        get_admin_templates(),
        template_name,
        format_user_datetime=format_user_datetime,
        user_time_element=user_time_element,
        display_timezone_name=display_timezone_name,
        time_reload_allowed=time_reload_allowed,
        viewer_time_context=viewer_time_context,
        cabinet_static_asset_url=cabinet_static_asset_url,
        admin_static_url=ADMIN_STATIC_URL,
        cabinet_static_url=CABINET_STATIC_URL,
        public_static_asset_url=public_static_asset_url,
        role_labels=ROLE_LABELS,
        status_labels=STATUS_LABELS,
        admin_label=admin_label,
        reason_label=reason_label,
        outcome_counts_text=outcome_counts_text,
        format_duration=format_duration,
        format_minutes=format_minutes,
        format_bytes=format_bytes,
        name_or_id=name_or_id,
        membership_reason_choices=MEMBERSHIP_REASON_CHOICES,
        deletion_reason_choices=DELETION_REASON_CHOICES,
        invitation_provider_choices=INVITATION_PROVIDER_CHOICES,
        audit_outcome_codes=AUDIT_OUTCOME_CHOICES,
        audit_object_codes=AUDIT_OBJECT_CHOICES,
        audit_action_labels=LABELS["audit_action"],
        processing_filter_codes=PROCESSING_FILTER_CODES,
        deletion_filter_codes=DELETION_FILTER_CODES,
        file_type_codes=FILE_TYPE_CODES,
        metric_family_codes=METRIC_FAMILY_CODES,
        **context,
    )


def admin_template_response(
    request: Request,
    template_name: str,
    *,
    status_code: int = 200,
    **context: Any,
) -> HTMLResponse:
    context.setdefault(
        "product_analytics_provider",
        build_request_browser_provider_context(
            request,
            "admin",
            principal=context.get("principal"),
            include_workspace=False,
        ),
    )
    return html_response(
        render_template(template_name, request=request, **context),
        status_code=status_code,
    )


def flash_from_request(request: object) -> dict[str, str] | None:
    """Short result message after a form action.

    The address carries only a short code (`?notice=...` or `?error=...`); the text
    comes from fixed dictionaries, so nothing typed by a person reaches the page.
    """
    if not isinstance(request, Request):
        return None
    error = request.query_params.get("error")
    if error:
        return {"kind": "error", "text": ERROR_TEXT.get(error, ERROR_TEXT["action_failed"])}
    notice = request.query_params.get("notice")
    if notice and notice in NOTICE_TEXT:
        return {"kind": "success", "text": NOTICE_TEXT[notice]}
    return None


def _csrf_token_for_principal(request: object, principal: object) -> str:
    if not isinstance(request, Request) or not isinstance(principal, AuthenticatedPrincipal):
        return ""
    if not principal.auth_via_session or principal.session_id is None:
        return ""
    secret = getattr(request.app.state, "web_csrf_secret", None)
    if not secret:
        return ""
    return issue_csrf_token(session_id=principal.session_id, secret=str(secret))
