from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from twobrain_rec_server.domain.statuses import (
    CustodyMetadataSafety,
    CustodyNormalUserAction,
    CustodyOwner,
    CustodyRetryClass,
)
from twobrain_rec_server.i18n import t
from twobrain_rec_server.observability.redaction import redact_mapping


@dataclass(slots=True)
class ProblemDetail(Exception):
    status: int
    code: str
    title: str
    detail: str | None = None
    type: str = "about:blank"
    custody_owner: str | None = None
    retry_class: str | None = None
    normal_user_action: str | None = None
    metadata_safety: str | None = None
    headers: Mapping[str, str] | None = None


def problem_response(problem: ProblemDetail, request: Request | None = None) -> JSONResponse:
    defaults = _custody_defaults(problem)
    body: dict[str, Any] = {
        "type": problem.type,
        "title": problem.title,
        "status": problem.status,
        "code": problem.code,
    }
    if problem.detail:
        body["detail"] = problem.detail
    body["custody_owner"] = problem.custody_owner or defaults["custody_owner"]
    body["retry_class"] = problem.retry_class or defaults["retry_class"]
    body["normal_user_action"] = problem.normal_user_action or defaults["normal_user_action"]
    body["metadata_safety"] = problem.metadata_safety or defaults["metadata_safety"]
    body["custody"] = {
        "owner": body["custody_owner"],
        "retry_class": body["retry_class"],
        "normal_user_action": body["normal_user_action"],
        "metadata_safety": body["metadata_safety"],
    }
    if request is not None:
        body["request_id"] = getattr(request.state, "request_id", None)
    headers = problem.headers
    route_name = getattr(request.scope.get("route"), "name", None) if request else None
    if route_name == "get_calendar_upload_session" or (
        route_name == "get_recording_sync_state" and request is not None
        and "include_calendar_match_receipt" in request.query_params
    ):
        headers = {**(headers or {}), "Cache-Control": "no-store"}
    return JSONResponse(
        status_code=problem.status,
        content=redact_mapping(body),
        media_type="application/problem+json",
        headers=headers,
    )


def _custody_defaults(problem: ProblemDetail) -> dict[str, str]:
    code = problem.code
    if code in {
        "auth_required",
        "session_expired",
        "tenant_context_missing",
        "tenant_scope_denied",
        "meeting_scope_denied",
        "session_scope_denied",
        "device_scope_denied",
    }:
        return _custody_default(
            owner=CustodyOwner.MEETING_OWNER,
            retry_class=CustodyRetryClass.PAUSED_UNTIL_USER_ACTION,
            action=CustodyNormalUserAction.SIGN_IN,
        )
    if code in {
        "recording_duration_exceeded",
        "upload_part_bytes_exceeded",
        "track_bytes_exceeded",
        "package_bytes_exceeded",
    }:
        return _custody_default(
            owner=CustodyOwner.WORKSPACE_ADMIN,
            retry_class=CustodyRetryClass.PAUSED_UNTIL_ADMIN_ACTION,
            action=CustodyNormalUserAction.NONE,
        )
    if code in {
        "storage_unavailable",
        "persistence_unavailable",
        "processing_store_unavailable",
        "cabinet_store_unavailable",
        "calendar_provider_timeout",
        "calendar_provider_unavailable",
        "calendar_rate_limited",
        "calendar_sync_stale",
    }:
        return _custody_default(
            owner=CustodyOwner.PRODUCT_AUTOMATIC,
            retry_class=CustodyRetryClass.AUTOMATIC,
            action=CustodyNormalUserAction.NONE,
        )
    if code in {
        "checksum_mismatch",
        "checksum_conflict",
        "range_conflict",
        "range_overlap",
        "expected_track_size_exceeded",
        "invalid_expected_track_size",
        "unexpected_track_role",
        "unexpected_expected_track_size_role",
        "invalid_part_number",
        "invalid_byte_offset",
        "idempotency_conflict",
        "active_upload_session_exists",
        "media_revision_conflict",
        "session_terminal",
        "meeting_deletion_active",
    }:
        return _custody_default(
            owner=CustodyOwner.WORKSPACE_ADMIN,
            retry_class=CustodyRetryClass.NOT_RETRYABLE,
            action=CustodyNormalUserAction.NONE,
        )
    if problem.status in {401, 403}:
        return _custody_default(
            owner=CustodyOwner.MEETING_OWNER,
            retry_class=CustodyRetryClass.PAUSED_UNTIL_USER_ACTION,
            action=CustodyNormalUserAction.SIGN_IN,
        )
    if problem.status == 413:
        return _custody_default(
            owner=CustodyOwner.WORKSPACE_ADMIN,
            retry_class=CustodyRetryClass.PAUSED_UNTIL_ADMIN_ACTION,
            action=CustodyNormalUserAction.NONE,
        )
    if problem.status in {408, 429, 503}:
        return _custody_default(
            owner=CustodyOwner.PRODUCT_AUTOMATIC,
            retry_class=CustodyRetryClass.AUTOMATIC,
            action=CustodyNormalUserAction.NONE,
        )
    return _custody_default(
        owner=CustodyOwner.WORKSPACE_ADMIN,
        retry_class=CustodyRetryClass.NOT_RETRYABLE,
        action=CustodyNormalUserAction.NONE,
    )


def _custody_default(
    *,
    owner: CustodyOwner,
    retry_class: CustodyRetryClass,
    action: CustodyNormalUserAction,
) -> dict[str, str]:
    return {
        "custody_owner": owner.value,
        "retry_class": retry_class.value,
        "normal_user_action": action.value,
        "metadata_safety": CustodyMetadataSafety.METADATA_ONLY.value,
    }


def _is_browser_cabinet_path(path: str) -> bool:
    return (
        path in {"/meetings", "/desktop/meetings"}
        or path.startswith(
            (
                "/meetings/",
                "/desktop/meetings/",
                "/share/",
                "/share-invitations/",
                "/api/v1/cabinet/share/",
            )
        )
    )


def _is_browser_auth_handoff_path(path: str) -> bool:
    if path == "/api/v1/cabinet/summary-sharing/preferences/form" or (
        path.startswith("/api/v1/cabinet/meetings/")
        and path.endswith("/summary-sharing/form")
    ):
        return True
    return path in {
        "/settings",
        "/settings/recording",
        "/settings/summaries",
        "/settings/workspace",
        "/settings/account",
        "/settings/notifications",
        "/settings/integrations/calendar",
        "/settings/billing",
        "/desktop/settings",
        "/desktop/settings/recording",
        "/desktop/settings/summaries",
        "/desktop/settings/workspace",
        "/desktop/settings/account",
        "/desktop/settings/notifications",
        "/desktop/settings/integrations/calendar",
        "/account",
        "/account/profile",
        "/account/security",
        "/account/notifications",
        "/account/fair-use",
        "/account/referrals",
        "/desktop/account",
        "/desktop/account/profile",
        "/desktop/account/security",
        "/desktop/account/notifications",
        "/desktop/account/fair-use",
        "/referrals",
        "/billing",
        "/connect-agent",
        "/settings/agents",
    } or path.startswith(("/billing/", "/referrals/", "/settings/provider-links/", "/shared-meetings/"))


def _is_browser_invitation_path(path: str) -> bool:
    return path.startswith("/share-invitations/")


def _is_summary_reader_path(path: str) -> bool:
    return path.startswith(("/api/v1/cabinet/public-shares/", "/api/v1/cabinet/summary-sharing/received/", "/api/v1/cabinet/summary-sharing/opt-out/"))


def _summary_unavailable_response(problem: ProblemDetail) -> HTMLResponse:
    from twobrain_rec_server.cabinet.rendering import render_shared_summary_unavailable_page
    from twobrain_rec_server.cabinet.templates import cabinet_html_response
    response = cabinet_html_response(render_shared_summary_unavailable_page(temporary=problem.status in {429, 503}), status_code=problem.status)
    if problem.headers:
        response.headers.update(problem.headers)
    return response


def _is_browser_admin_path(path: str) -> bool:
    return path == "/admin" or path.startswith("/admin/")


def _wants_html(request: Request) -> bool:
    accept = request.headers.get("accept", "").strip().lower()
    if "text/html" in accept:
        return True
    return (
        accept in {"", "*/*"}
        and _is_browser_invitation_path(request.url.path)
    )


def _wants_browser_auth_handoff(request: Request) -> bool:
    if request.method not in {"GET", "HEAD"}:
        return False
    accept = request.headers.get("accept", "").strip().lower()
    return ("text/html" in accept or accept in {"", "*/*"}) and _is_browser_auth_handoff_path(
        request.url.path
    )


def _share_invitation_unavailable_response(problem: ProblemDetail) -> HTMLResponse:
    from twobrain_rec_server.cabinet.rendering import render_share_invitation_unavailable_page
    from twobrain_rec_server.cabinet.templates import cabinet_html_response

    return cabinet_html_response(
        render_share_invitation_unavailable_page(),
        status_code=problem.status,
    )


def _safe_browser_login_next(request: Request) -> str:
    if request.url.path.startswith(
        ("/share/", "/share-invitations/", "/api/v1/cabinet/share/")
    ):
        return "/meetings"
    next_path = request.url.path
    if request.url.query:
        next_path = f"{next_path}?{request.url.query}"
    return next_path


async def problem_exception_handler(
    request: Request,
    exc: ProblemDetail,
) -> JSONResponse | HTMLResponse | RedirectResponse:
    if _is_summary_reader_path(request.url.path) and _wants_html(request) and exc.status in {400, 403, 404, 410, 422, 429, 503}:
        return _summary_unavailable_response(exc)
    if (
        _is_browser_invitation_path(request.url.path)
        and _wants_html(request)
        and exc.status in {400, 403, 404, 410}
    ):
        return _share_invitation_unavailable_response(exc)
    if exc.status == 401 and _is_browser_admin_path(request.url.path):
        next_path = request.url.path
        if request.url.query:
            next_path = f"{next_path}?{request.url.query}"
        return RedirectResponse(
            "/login?" + urlencode({"next": next_path, "error": exc.code}),
            status_code=303,
        )
    if exc.status in {401, 403} and (
        _wants_browser_auth_handoff(request)
        or (_is_browser_cabinet_path(request.url.path) and _wants_html(request))
    ):
        return RedirectResponse(
            "/login?" + urlencode({"next": _safe_browser_login_next(request), "error": exc.code}),
            status_code=303,
        )
    return problem_response(exc, request)


async def request_validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse | HTMLResponse:
    _ = exc
    if _is_summary_reader_path(request.url.path) and _wants_html(request):
        return _summary_unavailable_response(
            ProblemDetail(
                status=422,
                code="request_validation_error",
                title=t("Итоги недоступны", "AI Notes unavailable"),
            )
        )
    if _is_browser_invitation_path(request.url.path) and _wants_html(request):
        return _share_invitation_unavailable_response(
            ProblemDetail(
                status=422,
                code="request_validation_error",
                title="Request validation failed",
            )
        )
    return problem_response(
        ProblemDetail(
            status=422,
            code="request_validation_error",
            title="Request validation failed",
        ),
        request,
    )


def forbidden(code: str = "forbidden", title: str = "Forbidden") -> ProblemDetail:
    return ProblemDetail(status=403, code=code, title=title)


def not_found(code: str = "not_found", title: str = "Not found") -> ProblemDetail:
    return ProblemDetail(status=404, code=code, title=title)


def tenant_context_missing(title: str = "Tenant context missing") -> ProblemDetail:
    return ProblemDetail(status=403, code="tenant_context_missing", title=title)


def tenant_scope_denied(title: str = "Tenant scope denied") -> ProblemDetail:
    return ProblemDetail(status=403, code="tenant_scope_denied", title=title)


def tenant_mutation_denied(title: str = "Tenant mutation denied") -> ProblemDetail:
    return ProblemDetail(status=403, code="tenant_mutation_denied", title=title)


def tenant_resource_not_found(title: str = "Not found") -> ProblemDetail:
    return ProblemDetail(status=404, code="tenant_resource_not_found", title=title)
