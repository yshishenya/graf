from __future__ import annotations

from datetime import date
from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.admin.audit import read_admin_audit_journal
from twobrain_rec_server.admin.files import (
    admin_meeting_access,
    get_admin_file_detail,
    list_admin_files,
    load_workspace_meeting,
    record_admin_review_access,
)
from twobrain_rec_server.admin.invitations import (
    create_workspace_invitation,
    resend_workspace_invitation,
    revoke_workspace_invitation,
)
from twobrain_rec_server.admin.meeting_detection import build_meeting_detection_admin_model
from twobrain_rec_server.admin.metrics import get_admin_metrics
from twobrain_rec_server.admin.names import (
    list_user_options,
    load_meeting_titles,
    load_user_names,
)
from twobrain_rec_server.admin.presentation import (
    INVITATION_PROVIDER_CHOICES,
    MEMBERSHIP_REASON_CODES,
    METRIC_FAMILY_CODES,
    error_code_for_problem,
)
from twobrain_rec_server.admin.queries import (
    get_admin_overview_payload,
    load_admin_workspace_context,
)
from twobrain_rec_server.admin.templates import admin_template_response
from twobrain_rec_server.admin.usage import get_usage_summary
from twobrain_rec_server.admin.users import (
    get_workspace_user_detail,
    list_workspace_users,
    update_workspace_membership,
)
from twobrain_rec_server.admin.view_models import (
    build_audit_view,
    build_balance_view,
    build_error_view,
    build_file_detail_view,
    build_files_view,
    build_meeting_detection_view,
    build_metrics_view,
    build_overview_view,
    build_user_detail_view,
    build_users_view,
)
from twobrain_rec_server.api.ingest import get_request_storage
from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.api.schemas import ArtifactClass
from twobrain_rec_server.auth import email_delivery
from twobrain_rec_server.auth.context import AuthenticatedPrincipal, DeviceContext, TenantScope
from twobrain_rec_server.auth.dependencies import (
    get_device_context,
    get_principal,
    get_web_owner_tenant_scope,
    require_web_csrf,
)
from twobrain_rec_server.cabinet.egress import create_export_package
from twobrain_rec_server.cabinet.queries import latest_processing_result
from twobrain_rec_server.db.models import WorkspaceMembership
from twobrain_rec_server.db.tenant_context import apply_tenant_scope
from twobrain_rec_server.deletion.report import BOUNDED_DELETE_COPY
from twobrain_rec_server.deletion.service import request_meeting_deletion
from twobrain_rec_server.domain.statuses import DeletionReasonCode, DeletionRequestSource
from twobrain_rec_server.meeting_detection.admin_review import (
    load_meeting_detection_review,
    mark_candidate_non_target,
    request_candidate_validation,
)
from twobrain_rec_server.meeting_detection.global_review import (
    is_global_meeting_detection_operator,
    load_global_meeting_detection_review,
    mark_global_candidate_non_target,
    merge_global_candidate,
    promote_global_candidate,
    toggle_global_non_target_rule,
)

router = APIRouter(tags=["admin-web"])

WebTenantDependency = Depends(get_web_owner_tenant_scope)
PrincipalDependency = Depends(get_principal)
DeviceDependency = Depends(get_device_context)
WebCSRFDependency = Depends(require_web_csrf)
StorageDependency = Depends(get_request_storage)
# One `Annotated` type per kind: every parameter gets its own copy, so two filters of the
# same kind never end up reading the same query field.
AdminSearchQuery = Annotated[str | None, Query(max_length=120)]
AdminStatusQuery = Annotated[str | None, Query(max_length=64)]
# Browsers send empty fields as `name=`. Filters are therefore read as short strings and
# parsed here, so an untouched field means "no filter" instead of a 422 error page.
AdminDateQuery = Annotated[str | None, Query(max_length=32)]
AdminIntQuery = Annotated[str | None, Query(max_length=18)]
AdminUuidQuery = Annotated[str | None, Query(max_length=64)]
AdminChoiceQuery = Annotated[str | None, Query(max_length=32)]
AdminArtifactClassesForm = Form(default=[])
AdminDeletionReasonForm = Form(DeletionReasonCode.USER_REQUEST)
USERS_PATH = "/admin/users"
MEETING_DETECTION_PATH = "/admin/meeting-detection"
_MEMBERSHIP_ROLES = frozenset({"owner", "admin", "member"})
_MEMBERSHIP_STATUSES = frozenset({"active", "inactive", "blocked", "revoked"})
_INVITATION_PROVIDERS = frozenset(code for code, _ in INVITATION_PROVIDER_CHOICES if code)


async def get_admin_web_db_session(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
):
    sessionmaker = getattr(request.app.state, "db_sessionmaker", None)
    if sessionmaker is None:
        yield None
        return
    async with sessionmaker() as session:
        await apply_tenant_scope(session, tenant_scope)
        yield session


WebDbDependency = Depends(get_admin_web_db_session)


@router.get("/admin", response_class=HTMLResponse, include_in_schema=False)
async def admin_overview_page(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    if db is None:
        return _unavailable_response(request)
    try:
        context = await load_admin_workspace_context(
            db, tenant_scope=tenant_scope, principal=principal
        )
    except ProblemDetail:
        return _forbidden_response(request)
    overview = await get_admin_overview_payload(db, context=context)
    view = build_overview_view(
        workspace_name=context.workspace_name,
        actor_role=context.actor_role,
        overview=overview,
    )
    return admin_template_response(
        request,
        "admin/overview.html",
        view=view,
        page_title=view.page_title,
        principal=principal,
    )


@router.get("/admin/users", response_class=HTMLResponse, include_in_schema=False)
async def admin_users_page(
    request: Request,
    search: AdminSearchQuery = None,
    role: AdminChoiceQuery = None,
    status: AdminStatusQuery = None,
    invitation_status: AdminStatusQuery = None,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        role_filter = _query_choice(role, _MEMBERSHIP_ROLES)
    except _InvalidFilterError:
        return _invalid_filter_response(request, context, "users", USERS_PATH)
    users = await list_workspace_users(
        session,
        context=context,
        search=search,
        role=role_filter,
        status=status,
        invitation_status=invitation_status,
    )
    view = build_users_view(
        workspace_name=context.workspace_name, actor_role=context.actor_role, users=users
    )
    return admin_template_response(
        request,
        "admin/users.html",
        view=view,
        page_title=view.page_title,
        principal=principal,
    )


@router.get("/admin/users/{user_id}", response_class=HTMLResponse, include_in_schema=False)
async def admin_user_detail_page(
    request: Request,
    user_id: UUID,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        user = await get_workspace_user_detail(session, context=context, user_id=user_id)
    except ProblemDetail:
        return _denied_response(
            request,
            status_code=404,
            page_title="Пользователь не найден",
            reason="Пользователь не найден в этом рабочем пространстве.",
            context=context,
            active="users",
            back_href="/admin/users",
            back_label="К списку пользователей",
        )
    view = build_user_detail_view(
        workspace_name=context.workspace_name, actor_role=context.actor_role, user=user
    )
    return admin_template_response(
        request,
        "admin/user_detail.html",
        view=view,
        page_title=view.page_title,
        principal=principal,
    )


@router.get("/admin/files", response_class=HTMLResponse, include_in_schema=False)
async def admin_files_page(
    request: Request,
    search: AdminSearchQuery = None,
    owner_user_id: AdminUuidQuery = None,
    type: str | None = Query(default=None, max_length=32),
    date_from: AdminDateQuery = None,
    date_to: AdminDateQuery = None,
    processing_state: AdminStatusQuery = None,
    deletion_state: AdminStatusQuery = None,
    retention_state: AdminStatusQuery = None,
    min_size: AdminIntQuery = None,
    max_size: AdminIntQuery = None,
    min_duration: AdminIntQuery = None,
    max_duration: AdminIntQuery = None,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        filters = {
            "owner_user_id": _query_uuid(owner_user_id),
            "date_from": _query_date(date_from),
            "date_to": _query_date(date_to),
            "min_size": _query_int(min_size),
            "max_size": _query_int(max_size),
            "min_duration": _query_int(min_duration),
            "max_duration": _query_int(max_duration),
        }
    except _InvalidFilterError:
        return _invalid_filter_response(request, context, "files", "/admin/files")
    files = await list_admin_files(
        session,
        context=context,
        q=search,
        file_type=type,
        processing_state=processing_state,
        deletion_state=deletion_state,
        retention_state=retention_state,
        **filters,
    )
    user_names = await load_user_names(
        session,
        workspace_id=context.workspace_id,
        user_ids=[row["owner_user_id"] for row in files["files"]],
    )
    user_options = await list_user_options(session, workspace_id=context.workspace_id)
    view = build_files_view(
        workspace_name=context.workspace_name,
        actor_role=context.actor_role,
        files=files,
        user_names=user_names,
        user_options=user_options,
    )
    return admin_template_response(
        request,
        "admin/files.html",
        view=view,
        page_title=view.page_title,
        principal=principal,
    )


@router.get("/admin/files/{meeting_id}", response_class=HTMLResponse, include_in_schema=False)
async def admin_file_detail_page(
    request: Request,
    meeting_id: UUID,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        file = await get_admin_file_detail(session, context=context, meeting_id=meeting_id)
    except ProblemDetail:
        return _denied_response(
            request,
            status_code=404,
            page_title="Файл не найден",
            reason="Файл не найден в этом рабочем пространстве.",
            context=context,
            active="files",
            back_href="/admin/files",
            back_label="К списку файлов",
        )
    user_names = await load_user_names(
        session, workspace_id=context.workspace_id, user_ids=[file["owner_user_id"]]
    )
    view = build_file_detail_view(
        workspace_name=context.workspace_name,
        actor_role=context.actor_role,
        file=file,
        user_names=user_names,
    )
    return admin_template_response(
        request,
        "admin/file_detail.html",
        view=view,
        page_title=view.page_title,
        principal=principal,
    )


@router.get("/admin/balance", response_class=HTMLResponse, include_in_schema=False)
async def admin_balance_page(
    request: Request,
    date_from: AdminDateQuery = None,
    date_to: AdminDateQuery = None,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        parsed_from = _query_date(date_from)
        parsed_to = _query_date(date_to)
    except _InvalidFilterError:
        return _invalid_filter_response(request, context, "balance", "/admin/balance")
    usage = await get_usage_summary(
        session, context=context, date_from=parsed_from, date_to=parsed_to
    )
    user_names = await load_user_names(
        session,
        workspace_id=context.workspace_id,
        user_ids=[row["user_id"] for row in usage["top_consumers"]],
    )
    view = build_balance_view(
        workspace_name=context.workspace_name,
        actor_role=context.actor_role,
        usage=usage,
        user_names=user_names,
        filters={
            "date_from": parsed_from.isoformat() if parsed_from else None,
            "date_to": parsed_to.isoformat() if parsed_to else None,
        },
    )
    return admin_template_response(
        request,
        "admin/balance.html",
        view=view,
        page_title=view.page_title,
        principal=principal,
    )


@router.get("/admin/metrics", response_class=HTMLResponse, include_in_schema=False)
async def admin_metrics_page(
    request: Request,
    family: AdminChoiceQuery = None,
    date_from: AdminDateQuery = None,
    date_to: AdminDateQuery = None,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        family_filter = _query_choice(family, frozenset(METRIC_FAMILY_CODES))
        parsed_from = _query_date(date_from)
        parsed_to = _query_date(date_to)
    except _InvalidFilterError:
        return _invalid_filter_response(request, context, "metrics", "/admin/metrics")
    metrics = await get_admin_metrics(
        session,
        context=context,
        family=family_filter,
        date_from=parsed_from,
        date_to=parsed_to,
    )
    view = build_metrics_view(
        workspace_name=context.workspace_name,
        actor_role=context.actor_role,
        metrics=metrics,
        filters={
            "family": family_filter,
            "date_from": parsed_from.isoformat() if parsed_from else None,
            "date_to": parsed_to.isoformat() if parsed_to else None,
        },
    )
    return admin_template_response(
        request,
        "admin/metrics.html",
        view=view,
        page_title=view.page_title,
        principal=principal,
    )


@router.get("/admin/meeting-detection", response_class=HTMLResponse, include_in_schema=False)
async def admin_meeting_detection_page(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    is_operator = is_global_meeting_detection_operator(
        context, getattr(request.app.state, "settings", None)
    )
    review = await load_meeting_detection_review(session, context=context)
    global_review = await load_global_meeting_detection_review(
        session, is_operator=is_operator
    )
    view = build_meeting_detection_view(
        workspace_name=context.workspace_name,
        actor_role=context.actor_role,
        meeting_detection=build_meeting_detection_admin_model(review, global_review=global_review),
    )
    return admin_template_response(
        request,
        "admin/meeting_detection.html",
        view=view,
        page_title=view.page_title,
        principal=principal,
    )


@router.post(
    "/admin/meeting-detection/candidates/{candidate_id}/mark-non-target",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def admin_meeting_detection_mark_non_target_form(
    request: Request,
    candidate_id: UUID,
    reason_code: str | None = Form(None),
    confirm: str | None = Form(None),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    if confirm != "true":
        return _redirect(MEETING_DETECTION_PATH, error="confirm_required")
    try:
        await mark_candidate_non_target(
            session,
            context=context,
            candidate_id=candidate_id,
            reason_code=_blank_to_none(reason_code),
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _problem_redirect(MEETING_DETECTION_PATH, problem)
    return _redirect(MEETING_DETECTION_PATH, notice="candidate_non_target")


@router.post(
    "/admin/meeting-detection/candidates/{candidate_id}/request-validation",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def admin_meeting_detection_request_validation_form(
    request: Request,
    candidate_id: UUID,
    validation_kind: str = Form("runtime"),
    reason_code: str | None = Form(None),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        await request_candidate_validation(
            session,
            context=context,
            candidate_id=candidate_id,
            validation_kind=validation_kind,
            reason_code=_blank_to_none(reason_code),
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _problem_redirect(MEETING_DETECTION_PATH, problem)
    return _redirect(MEETING_DETECTION_PATH, notice="candidate_validation")


@router.post(
    "/admin/meeting-detection/global/{candidate_id}/promote",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def admin_meeting_detection_global_promote_form(
    request: Request,
    candidate_id: UUID,
    target_id: str | None = Form(None),
    display_name: str | None = Form(None),
    market: str = Form("global"),
    enable_prompt: str | None = Form(None),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    is_operator = is_global_meeting_detection_operator(
        context, getattr(request.app.state, "settings", None)
    )
    try:
        await promote_global_candidate(
            session,
            context=context,
            is_operator=is_operator,
            candidate_id=candidate_id,
            target_id=_blank_to_none(target_id),
            display_name=_blank_to_none(display_name),
            market=market,
            enable_prompt=enable_prompt == "true",
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _problem_redirect(MEETING_DETECTION_PATH, problem)
    return _redirect(MEETING_DETECTION_PATH, notice="global_candidate_promoted")


@router.post(
    "/admin/meeting-detection/global/{candidate_id}/merge",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def admin_meeting_detection_global_merge_form(
    request: Request,
    candidate_id: UUID,
    target_id: str = Form(...),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    is_operator = is_global_meeting_detection_operator(
        context, getattr(request.app.state, "settings", None)
    )
    try:
        await merge_global_candidate(
            session,
            context=context,
            is_operator=is_operator,
            candidate_id=candidate_id,
            target_id=target_id.strip(),
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _problem_redirect(MEETING_DETECTION_PATH, problem)
    return _redirect(MEETING_DETECTION_PATH, notice="global_candidate_merged")


@router.post(
    "/admin/meeting-detection/global/{candidate_id}/non-target",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def admin_meeting_detection_global_non_target_form(
    request: Request,
    candidate_id: UUID,
    reason_code: str | None = Form(None),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    is_operator = is_global_meeting_detection_operator(
        context, getattr(request.app.state, "settings", None)
    )
    try:
        await mark_global_candidate_non_target(
            session,
            context=context,
            is_operator=is_operator,
            candidate_id=candidate_id,
            reason_code=_blank_to_none(reason_code),
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _problem_redirect(MEETING_DETECTION_PATH, problem)
    return _redirect(MEETING_DETECTION_PATH, notice="global_candidate_non_target")


@router.post(
    "/admin/meeting-detection/global-non-target/{rule_id}/toggle",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def admin_meeting_detection_global_rule_toggle_form(
    request: Request,
    rule_id: UUID,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    is_operator = is_global_meeting_detection_operator(
        context, getattr(request.app.state, "settings", None)
    )
    try:
        await toggle_global_non_target_rule(
            session,
            context=context,
            is_operator=is_operator,
            rule_id=rule_id,
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _problem_redirect(MEETING_DETECTION_PATH, problem)
    return _redirect(MEETING_DETECTION_PATH, notice="global_rule_toggled")


@router.get("/admin/audit", response_class=HTMLResponse, include_in_schema=False)
async def admin_audit_page(
    request: Request,
    date_from: AdminDateQuery = None,
    date_to: AdminDateQuery = None,
    user_id: AdminUuidQuery = None,
    action: str | None = Query(default=None, max_length=120),
    object_kind: str | None = Query(default=None, max_length=64),
    object_id: str | None = Query(default=None, max_length=160),
    outcome: str | None = Query(default=None, max_length=32),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        parsed_from = _query_date(date_from)
        parsed_to = _query_date(date_to)
        parsed_user = _query_uuid(user_id)
    except _InvalidFilterError:
        return _invalid_filter_response(request, context, "audit", "/admin/audit")
    audit = await read_admin_audit_journal(
        session,
        context=context,
        date_from=parsed_from,
        date_to=parsed_to,
        user_id=parsed_user,
        action=action,
        object_kind=object_kind,
        object_id=object_id,
        outcome=outcome,
    )
    entries = audit["entries"]
    user_names = await load_user_names(
        session,
        workspace_id=context.workspace_id,
        user_ids=[entry["actor_user_id"] for entry in entries]
        + [entry["object_id"] for entry in entries if entry["object_kind"] == "user"],
    )
    meeting_titles = await load_meeting_titles(
        session,
        workspace_id=context.workspace_id,
        meeting_ids=[entry["object_id"] for entry in entries if entry["object_kind"] == "meeting"],
    )
    user_options = await list_user_options(session, workspace_id=context.workspace_id)
    view = build_audit_view(
        workspace_name=context.workspace_name,
        actor_role=context.actor_role,
        audit=audit,
        user_names=user_names,
        meeting_titles=meeting_titles,
        user_options=user_options,
    )
    return admin_template_response(
        request,
        "admin/audit.html",
        view=view,
        page_title=view.page_title,
        principal=principal,
    )


@router.post("/admin/invitations", include_in_schema=False, dependencies=[WebCSRFDependency])
async def admin_create_invitation_form(
    request: Request,
    target_contact: str = Form(...),
    invited_role: str = Form("member"),
    target_provider: str | None = Form(None),
    confirm: str | None = Form(None),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    provider = _blank_to_none(target_provider)
    if invited_role not in {"owner", "admin", "member"} or (
        provider is not None and provider not in _INVITATION_PROVIDERS
    ):
        return _redirect(USERS_PATH, error="status_422")
    if invited_role == "owner" and confirm != "true":
        return _redirect(USERS_PATH, error="confirm_required")
    try:
        await create_workspace_invitation(
            session,
            context=context,
            target_contact=target_contact,
            target_provider=provider,
            invited_role=invited_role,
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _problem_redirect(USERS_PATH, problem)
    return _redirect(USERS_PATH, notice="invitation_created")


@router.post(
    "/admin/invitations/{invitation_id}/revoke",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def admin_revoke_invitation_form(
    request: Request,
    invitation_id: UUID,
    reason_code: str | None = Form(None),
    confirm: str | None = Form(None),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    if confirm != "true":
        return _redirect(USERS_PATH, error="confirm_required")
    try:
        await revoke_workspace_invitation(
            session,
            context=context,
            invitation_id=invitation_id,
            reason_code=_blank_to_none(reason_code),
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _problem_redirect(USERS_PATH, problem)
    return _redirect(USERS_PATH, notice="invitation_revoked")


@router.post(
    "/admin/invitations/{invitation_id}/resend",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def admin_resend_invitation_form(
    request: Request,
    invitation_id: UUID,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        invitation = await resend_workspace_invitation(
            session,
            context=context,
            invitation_id=invitation_id,
        )
        if "@" not in invitation.target_contact:
            raise ProblemDetail(
                status=409,
                code="invitation_resend_unavailable",
                title="Invitation resend unavailable",
            )
        try:
            await email_delivery.send_workspace_invitation_review_notice(
                settings=request.app.state.settings,
                recipient_email=invitation.target_contact,
            )
        except email_delivery.EmailLoginDeliveryError as exc:
            raise ProblemDetail(
                status=503,
                code="invitation_delivery_unavailable",
                title="Invitation delivery unavailable",
            ) from exc
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _problem_redirect(USERS_PATH, problem)
    return _redirect(USERS_PATH, notice="invitation_resent")


@router.post(
    "/admin/users/{user_id}/membership", include_in_schema=False, dependencies=[WebCSRFDependency]
)
async def admin_update_membership_form(
    request: Request,
    user_id: UUID,
    role: str | None = Form(None),
    status: str | None = Form(None),
    reason_code: str | None = Form(None),
    confirm: str | None = Form(None),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    page = f"/admin/users/{user_id}"
    requested_role = _blank_to_none(role)
    requested_status = _blank_to_none(status)
    if (requested_role is not None and requested_role not in _MEMBERSHIP_ROLES) or (
        requested_status is not None and requested_status not in _MEMBERSHIP_STATUSES
    ):
        return _redirect(page, error="status_422")
    current = await session.get(
        WorkspaceMembership, {"workspace_id": context.workspace_id, "user_id": user_id}
    )
    if current is not None:
        # Picking the value the person already has is not a change.
        requested_role = None if requested_role == current.role else requested_role
        requested_status = None if requested_status == current.status else requested_status
    if requested_role is None and requested_status is None:
        return _redirect(page, notice="membership_unchanged")
    # Changing a role, or taking access away, needs an explicit "I understand".
    needs_confirmation = requested_role is not None or requested_status not in {None, "active"}
    if needs_confirmation and confirm != "true":
        return _redirect(page, error="confirm_required")
    reason = _blank_to_none(reason_code)
    try:
        await update_workspace_membership(
            session,
            context=context,
            target_user_id=user_id,
            requested_role=requested_role,
            requested_status=requested_status,
            reason_code=reason if reason in MEMBERSHIP_REASON_CODES else None,
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        if problem.code == "admin_user_not_found":
            return _problem_redirect(USERS_PATH, problem)
        return _problem_redirect(page, problem)
    return _redirect(page, notice="membership_updated")


@router.post(
    "/admin/files/{meeting_id}/review-access",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def admin_review_access_form(
    request: Request,
    meeting_id: UUID,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        response = await record_admin_review_access(session, context=context, meeting_id=meeting_id)
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _file_problem_redirect(meeting_id, problem)
    return _redirect(str(response["review_path"]), notice="review_logged")


@router.post(
    "/admin/files/{meeting_id}/exports", include_in_schema=False, dependencies=[WebCSRFDependency]
)
async def admin_export_file_form(
    request: Request,
    meeting_id: UUID,
    artifact_classes: list[str] = AdminArtifactClassesForm,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    try:
        meeting = await load_workspace_meeting(session, context.workspace_id, meeting_id)
        result = await latest_processing_result(
            session, workspace_id=context.workspace_id, meeting_id=meeting_id
        )
        requested = _artifact_classes_from_form(artifact_classes)
        await create_export_package(
            session,
            meeting=meeting,
            access=admin_meeting_access(context),
            requested_artifacts=requested,
            result=result,
            actor_user_id=principal.user_id,
            device_id=device.device_id,
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _file_problem_redirect(meeting_id, problem)
    return _redirect(f"/admin/files/{meeting_id}", notice="export_requested")


@router.post(
    "/admin/files/{meeting_id}/deletion-requests",
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def admin_delete_file_form(
    request: Request,
    meeting_id: UUID,
    confirm: str | None = Form(None),
    reason_code: DeletionReasonCode = AdminDeletionReasonForm,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = WebDbDependency,
) -> Response:
    loaded = await _load_web_admin_context(
        request, tenant_scope=tenant_scope, principal=principal, db=db
    )
    if isinstance(loaded, HTMLResponse):
        return loaded
    context, session = loaded
    if confirm != "true":
        return _denied_response(
            request,
            status_code=422,
            page_title="Подтвердите удаление",
            reason="Для удаления встречи нужно поставить галочку подтверждения.",
            principal=principal,
            context=context,
            active="files",
            back_href=f"/admin/files/{meeting_id}",
            back_label="Назад к встрече",
        )
    try:
        from twobrain_rec_server.workflows.temporal_client import get_app_temporal_client

        meeting = await load_workspace_meeting(session, context.workspace_id, meeting_id)
        await request_meeting_deletion(
            session,
            meeting=meeting,
            actor_user_id=principal.user_id,
            device_id=device.device_id,
            confirmation_boundary=BOUNDED_DELETE_COPY,
            backup_expiry_days=request.app.state.settings.retention_backup_expiry_days,
            local_buffer_expiry_days=request.app.state.settings.retention_local_buffer_expiry_days,
            request_source=DeletionRequestSource.ADMIN,
            reason_code=reason_code,
            storage=storage,
            temporal_client=await get_app_temporal_client(request.app),
        )
        await session.commit()
    except ProblemDetail as problem:
        await session.rollback()
        return _file_problem_redirect(meeting_id, problem)
    return _redirect(f"/admin/files/{meeting_id}", notice="deletion_requested")


async def _load_web_admin_context(
    request: Request,
    *,
    tenant_scope: TenantScope,
    principal: AuthenticatedPrincipal,
    db: AsyncSession | None,
) -> tuple[object, AsyncSession] | HTMLResponse:
    if db is None:
        return _unavailable_response(request)
    try:
        context = await load_admin_workspace_context(
            db, tenant_scope=tenant_scope, principal=principal
        )
    except ProblemDetail:
        return _forbidden_response(request)
    return context, db


def _unavailable_response(request: Request) -> HTMLResponse:
    return _denied_response(
        request,
        status_code=503,
        page_title="Админка временно недоступна",
        reason="Обновите страницу через несколько минут. Если не помогает, обратитесь в поддержку.",
    )


def _forbidden_response(request: Request) -> HTMLResponse:
    return _denied_response(
        request,
        status_code=403,
        page_title="Нет доступа",
        reason="Админка доступна только владельцам и администраторам рабочего пространства.",
    )


def _denied_response(
    request: Request,
    *,
    status_code: int,
    page_title: str,
    reason: str,
    principal: AuthenticatedPrincipal | None = None,
    context: object | None = None,
    active: str = "overview",
    back_href: str | None = None,
    back_label: str = "Назад",
) -> HTMLResponse:
    """Error page: its own title, a way back, and the admin menu when we know the workspace."""
    view = (
        build_error_view(
            workspace_name=context.workspace_name,  # type: ignore[attr-defined]
            actor_role=context.actor_role,  # type: ignore[attr-defined]
            page_title=page_title,
            active=active,
        )
        if context is not None
        else None
    )
    return admin_template_response(
        request,
        "admin/access_denied.html",
        status_code=status_code,
        page_title=page_title,
        reason=reason,
        principal=principal,
        view=view,
        back_href=back_href,
        back_label=back_label,
    )


def _redirect(
    path: str, *, notice: str | None = None, error: str | None = None
) -> RedirectResponse:
    """Redirect back to a page with a short result code (never a typed value)."""
    params = {"error": error} if error else {"notice": notice} if notice else {}
    separator = "&" if "?" in path else "?"
    target = f"{path}{separator}{urlencode(params)}" if params else path
    return RedirectResponse(target, status_code=303)


def _problem_redirect(path: str, problem: ProblemDetail) -> RedirectResponse:
    return _redirect(path, error=error_code_for_problem(problem.status, problem.code))


def _file_problem_redirect(meeting_id: UUID, problem: ProblemDetail) -> RedirectResponse:
    path = "/admin/files" if problem.code == "meeting_not_found" else f"/admin/files/{meeting_id}"
    return _problem_redirect(path, problem)


class _InvalidFilterError(ValueError):
    """A filter value that is neither empty nor valid."""


def _query_uuid(value: str | None) -> UUID | None:
    text = _blank_to_none(value)
    if text is None:
        return None
    try:
        return UUID(text)
    except ValueError as exc:
        raise _InvalidFilterError from exc


def _query_date(value: str | None) -> date | None:
    text = _blank_to_none(value)
    if text is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise _InvalidFilterError from exc


def _query_int(value: str | None) -> int | None:
    text = _blank_to_none(value)
    if text is None:
        return None
    if not text.isascii() or not text.isdigit():
        raise _InvalidFilterError
    return int(text)


def _query_choice(value: str | None, allowed: frozenset[str]) -> str | None:
    text = _blank_to_none(value)
    if text is None:
        return None
    if text not in allowed:
        raise _InvalidFilterError
    return text


def _invalid_filter_response(
    request: Request, context: object, active: str, back_href: str
) -> HTMLResponse:
    return _denied_response(
        request,
        status_code=422,
        page_title="Неверное значение фильтра",
        reason="Одно из значений фильтра не подходит. Сбросьте фильтры и выберите значения из списков.",
        context=context,
        active=active,
        back_href=back_href,
        back_label="Сбросить фильтры",
    )


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _artifact_classes_from_form(values: list[str]) -> list[ArtifactClass]:
    allowed = {"audio", "transcript", "summary"}
    requested = [value for value in values if value in allowed]
    if not requested:
        requested = ["audio", "transcript", "summary"]
    return requested  # type: ignore[return-value]
