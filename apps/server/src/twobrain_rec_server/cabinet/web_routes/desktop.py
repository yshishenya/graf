from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.api.cabinet import ShareOperationDbDependency
from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
from twobrain_rec_server.auth.dependencies import (
    set_desktop_calendar_auth_cookie,
)
from twobrain_rec_server.cabinet.onboarding import read_onboarding_ui_state
from twobrain_rec_server.cabinet.queries import (
    get_account_profile_view,
    get_cabinet_meeting_review,
    get_calendar_settings_surface,
    list_cabinet_meetings,
    list_shared_with_me_meetings,
)
from twobrain_rec_server.cabinet.rendering import (
    calendar_settings_notice_codes,
    manual_upload_limits_from_settings,
    render_calendar_settings_fragment,
    render_calendar_settings_page,
    render_meeting_detail_fragment,
    render_meeting_detail_page,
    render_meeting_list_fragment,
    render_meeting_list_page,
    render_meeting_unavailable_page,
    render_shared_with_me_page,
)
from twobrain_rec_server.cabinet.review_policy_rendering import render_meeting_share_fragment
from twobrain_rec_server.cabinet.templates import (
    cabinet_html_response,
)
from twobrain_rec_server.cabinet.web_routes.support import (
    CabinetAccessFilter,
    CabinetLimitQuery,
    CabinetPollStepQuery,
    CabinetSearchQuery,
    CabinetSortQuery,
    CabinetStatusFilter,
    CalendarConnectResultQuery,
    CalendarDisconnectResultQuery,
    CalendarPolicyLimitedQuery,
    CalendarPreferencesResultQuery,
    CalendarSelectionResultQuery,
    CalendarSyncResultQuery,
    PrincipalDependency,
    StorageDependency,
    WebDbDependency,
    WebTenantDependency,
    _csrf_token_for_principal,
    _is_hx_request,
    _normalize_web_meeting_status_filter,
    _request_path_with_query,
)
from twobrain_rec_server.product_analytics.browser_context import (
    build_request_browser_provider_context,
)

router = APIRouter(tags=["cabinet-web"])


def _meeting_unavailable_response(
    request: Request,
    *,
    csrf_token: str | None,
) -> HTMLResponse:
    if _is_hx_request(request):
        raise ProblemDetail(status=404, code="meeting_not_found", title="Meeting not found")
    return cabinet_html_response(
        render_meeting_unavailable_page(embedded=True, csrf_token=csrf_token),
        status_code=404,
    )


@router.get("/desktop/meetings", response_class=HTMLResponse, include_in_schema=False)
async def embedded_meeting_list_page(
    request: Request,
    q: str | None = CabinetSearchQuery,
    status: CabinetStatusFilter = None,
    access: CabinetAccessFilter = None,
    sort: str = CabinetSortQuery,
    limit: int = CabinetLimitQuery,
    poll_step: int = CabinetPollStepQuery,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    response = await list_cabinet_meetings(
        db,
        workspace_id=tenant_scope.workspace_id,
        viewer_user_id=principal.user_id,
        storage=storage,
        q=q,
        status=status,
        group_status_filter=True,
        visible_title_search=True,
        access=access,
        sort=sort,
        unknown_sort_fallback="started_desc",
        normalize_response_sort=True,
        limit=limit,
    )

    raw_status = request.query_params.get("status")
    canonical_status = _normalize_web_meeting_status_filter(raw_status)
    status_was_normalized = (
        isinstance(raw_status, str) and raw_status != "" and canonical_status != raw_status
    )
    sort_was_normalized = sort != response.filters.sort
    needs_url_normalization = sort_was_normalized or status_was_normalized
    canonical_path = (
        _request_path_with_query(
            request,
            sort_override=response.filters.sort if sort_was_normalized else None,
            status_override=status if status_was_normalized else None,
        )
        if needs_url_normalization
        else _request_path_with_query(request)
    )
    if needs_url_normalization and not _is_hx_request(request):
        return RedirectResponse(url=canonical_path, status_code=303)
    if _is_hx_request(request):
        result = cabinet_html_response(
            render_meeting_list_fragment(
                response, embedded=True, poll_url=canonical_path, limit=limit, poll_step=poll_step
            ),
            hx_request=True,
        )
        if needs_url_normalization:
            result.headers["HX-Replace-Url"] = canonical_path
        return result
    profile = await get_account_profile_view(db, tenant_scope)
    calendar_surface = await get_calendar_settings_surface(
        db,
        tenant_scope,
        settings=request.app.state.settings,
    )
    from twobrain_rec_server.cabinet.onboarding import build_onboarding_quickstart_view

    onboarding_quickstart = await build_onboarding_quickstart_view(
        request,
        db,
        workspace_id=tenant_scope.workspace_id,
        user_id=principal.user_id,
        has_real_meeting=bool(response.items),
        has_calendar=bool(calendar_surface and calendar_surface.sources),
        embedded=True,
    )
    return cabinet_html_response(
        render_meeting_list_page(
            response,
            embedded=True,
            calendar_surface=calendar_surface,
            display_timezone=profile.timezone,
            csrf_token=_csrf_token_for_principal(request, principal),
            poll_url=canonical_path,
            limit=limit,
            poll_step=poll_step,
            upload_limits=manual_upload_limits_from_settings(request.app.state.settings),
            profile=profile,
            onboarding_quickstart=onboarding_quickstart,
            product_analytics_provider=build_request_browser_provider_context(
                request,
                "embedded_desktop_webview",
                principal=principal,
                tenant_scope=tenant_scope,
                device_class="desktop_webview",
            ),
        )
    )


@router.get("/desktop/shared-with-me", response_class=HTMLResponse, include_in_schema=False)
async def embedded_shared_with_me_list_page(
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
) -> HTMLResponse:
    sessionmaker = getattr(request.app.state, "db_sessionmaker", None)
    if sessionmaker is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    items = await list_shared_with_me_meetings(
        sessionmaker,
        recipient_scope=tenant_scope,
        embedded=True,
    )
    async with sessionmaker() as profile_db:
        profile = await get_account_profile_view(profile_db, tenant_scope)
    return cabinet_html_response(
        render_shared_with_me_page(
            items,
            embedded=True,
            csrf_token=_csrf_token_for_principal(request, principal),
            profile=profile,
            product_analytics_provider=build_request_browser_provider_context(
                request,
                "embedded_desktop_webview",
                principal=principal,
                tenant_scope=tenant_scope,
                device_class="desktop_webview",
            ),
        )
    )


@router.get("/desktop/meetings/{meeting_id}", response_class=HTMLResponse, include_in_schema=False)
async def embedded_meeting_detail_page(
    request: Request,
    meeting_id: str,
    calendar_context_action: str | None = Query(default=None, pattern="^change$"),
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    try:
        parsed_meeting_id = UUID(meeting_id)
    except ValueError:
        return _meeting_unavailable_response(
            request,
            csrf_token=_csrf_token_for_principal(request, principal),
        )
    result_view_selection = {}
    response = await get_cabinet_meeting_review(
        db,
        result_view_selection=result_view_selection,
        workspace_id=tenant_scope.workspace_id,
        meeting_id=parsed_meeting_id,
        viewer_user_id=principal.user_id,
        selected_summary_template_key=request.query_params.get("summary_format"),
        storage=storage,
        include_calendar_correction_candidates=calendar_context_action == "change",
        external_invitations_enabled=request.app.state.settings.share_external_invitations_enabled,
        invitation_encryption_key=(
            request.app.state.settings.credential_encryption_key_file.read_bytes().strip()
            if request.app.state.settings.credential_encryption_key_file is not None
            else None
        ),
    )
    if response is None:
        return _meeting_unavailable_response(
            request,
            csrf_token=_csrf_token_for_principal(request, principal),
        )
    if response.access is not None and not response.access.can_view_full_meeting:
        return RedirectResponse(
            url=(
                f"/shared-meetings/{parsed_meeting_id}" f"?workspace_id={tenant_scope.workspace_id}"
            ),
            status_code=302,
        )
    from sqlalchemy import select

    from twobrain_rec_server.cabinet.summary_autosend import get_preferences
    from twobrain_rec_server.cabinet.viral_sharing import (
        find_shared_parallel_meetings_for_owner_meeting,
        resolve_active_referral_token,
    )
    from twobrain_rec_server.cabinet.web_routes.result_views import optional_result_view_proofs
    from twobrain_rec_server.db.models import Meeting, Workspace

    result_view_proofs = await optional_result_view_proofs(
        request, principal=principal, workspace_id=tenant_scope.workspace_id,
        meeting_id=parsed_meeting_id, review=response, selection=result_view_selection,
        embedded=True,
    )
    pref = await get_preferences(
        db, workspace_id=tenant_scope.workspace_id, owner_user_id=principal.user_id
    )
    viral_copy_footer_enabled = bool(getattr(pref, "viral_copy_footer_enabled", True))
    base_url = str(request.app.state.settings.public_base_url).rstrip("/")
    personal_ws_id = (
        await db.scalar(
            select(Workspace.id).where(
                Workspace.organization_id == tenant_scope.organization_id,
                Workspace.owner_user_id == principal.user_id,
                Workspace.kind == "personal",
            )
        )
        or tenant_scope.workspace_id
    )
    ref_tok = await resolve_active_referral_token(
        db,
        settings=request.app.state.settings,
        inviter_user_id=principal.user_id,
        workspace_id=personal_ws_id,
        ensure_active=False,
    )
    viral_referral_url = f"{base_url}/r/{ref_tok}" if ref_tok else f"{base_url}/"
    owner_meeting_row = await db.scalar(
        select(Meeting).where(
            Meeting.workspace_id == tenant_scope.workspace_id,
            Meeting.id == parsed_meeting_id,
        )
    )
    shared_parallel_meetings = (
        await find_shared_parallel_meetings_for_owner_meeting(
            db,
            viewer_user_id=principal.user_id,
            owner_meeting=owner_meeting_row,
        )
        if owner_meeting_row is not None
        else []
    )
    profile = await get_account_profile_view(db, tenant_scope)
    if _is_hx_request(request):
        return cabinet_html_response(
            render_meeting_detail_fragment(
                response,
                result_view_proofs=result_view_proofs,
                embedded=True,
                csrf_token=_csrf_token_for_principal(request, principal),
                poll_url=_request_path_with_query(request),
                profile=profile,
                viral_copy_footer_enabled=viral_copy_footer_enabled,
                viral_referral_url=viral_referral_url,
                shared_parallel_meetings=shared_parallel_meetings,
                first_result_hint_dismissed=read_onboarding_ui_state(
                    request, user_id=tenant_scope.user_id
                ).first_result_hint_dismissed,
            ),
            hx_request=True,
        )
    return cabinet_html_response(
        render_meeting_detail_page(
            response,
            result_view_proofs=result_view_proofs,
            embedded=True,
            csrf_token=_csrf_token_for_principal(request, principal),
            poll_url=_request_path_with_query(request),
            profile=profile,
            viral_copy_footer_enabled=viral_copy_footer_enabled,
            viral_referral_url=viral_referral_url,
            shared_parallel_meetings=shared_parallel_meetings,
            first_result_hint_dismissed=read_onboarding_ui_state(
                request, user_id=tenant_scope.user_id
            ).first_result_hint_dismissed,
            product_analytics_provider=build_request_browser_provider_context(
                request,
                "meeting_result_detail",
                principal=principal,
                tenant_scope=tenant_scope,
                device_class="desktop_webview",
            ),
        )
    )


@router.get(
    "/desktop/meetings/{meeting_id}/share",
    response_class=HTMLResponse,
    include_in_schema=False,
)
async def embedded_meeting_share_fragment(
    request: Request,
    meeting_id: UUID,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    storage: object = StorageDependency,
    db: AsyncSession | None = ShareOperationDbDependency,
) -> HTMLResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    response = await get_cabinet_meeting_review(
        db,
        workspace_id=db.info.get("share_owner_workspace", tenant_scope.workspace_id),
        meeting_id=meeting_id,
        viewer_user_id=principal.user_id,
        storage=storage,
        external_invitations_enabled=request.app.state.settings.share_external_invitations_enabled,
        invitation_encryption_key=(
            request.app.state.settings.credential_encryption_key_file.read_bytes().strip()
            if request.app.state.settings.credential_encryption_key_file is not None
            else None
        ),
    )
    if response is None or response.access is None or not response.access.can_share:
        return _meeting_unavailable_response(
            request,
            csrf_token=_csrf_token_for_principal(request, principal),
        )
    return cabinet_html_response(render_meeting_share_fragment(response, share_workspace_id=db.info.get("share_owner_workspace")), hx_request=True)


@router.get(
    "/desktop/settings/integrations/calendar", response_class=HTMLResponse, include_in_schema=False
)
async def embedded_calendar_settings_page(
    request: Request,
    connect_result: str | None = CalendarConnectResultQuery,
    policy_limited: str | None = CalendarPolicyLimitedQuery,
    selection_result: str | None = CalendarSelectionResultQuery,
    preferences_result: str | None = CalendarPreferencesResultQuery,
    sync_result: str | None = CalendarSyncResultQuery,
    disconnect_result: str | None = CalendarDisconnectResultQuery,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    if db is None:
        raise ProblemDetail(
            status=503, code="cabinet_store_unavailable", title="Cabinet store unavailable"
        )
    surface = await get_calendar_settings_surface(
        db,
        tenant_scope,
        settings=request.app.state.settings,
        notice_codes=calendar_settings_notice_codes(
            connect_result=connect_result,
            policy_limited=policy_limited,
            selection_result=selection_result,
            preferences_result=preferences_result,
            sync_result=sync_result,
            disconnect_result=disconnect_result,
        ),
    )
    if _is_hx_request(request):
        response = cabinet_html_response(
            render_calendar_settings_fragment(
                surface,
                embedded=True,
                csrf_token=_csrf_token_for_principal(request, principal, tenant_scope=tenant_scope),
            ),
            hx_request=True,
        )
        set_desktop_calendar_auth_cookie(
            response,
            request=request,
            principal=principal,
            tenant_scope=tenant_scope,
        )
        return response
    profile = await get_account_profile_view(db, tenant_scope)
    response = cabinet_html_response(
        render_calendar_settings_page(
            surface,
            embedded=True,
            csrf_token=_csrf_token_for_principal(request, principal, tenant_scope=tenant_scope),
            profile=profile,
            product_analytics_provider=build_request_browser_provider_context(
                request,
                "settings",
                principal=principal,
                tenant_scope=tenant_scope,
                device_class="desktop_webview",
            ),
        )
    )
    set_desktop_calendar_auth_cookie(
        response,
        request=request,
        principal=principal,
        tenant_scope=tenant_scope,
    )
    return response


@router.get("/desktop/meeting-detection/windows-targets", include_in_schema=False)
async def desktop_windows_target_registry(
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
) -> Response:
    """Публичный обновляемый каталог приложений для автозаписи на Windows (EXE + подпись издателя)."""
    from twobrain_rec_server.meeting_detection.windows_targets import (
        windows_target_registry_document,
        windows_target_registry_etag,
    )

    document = windows_target_registry_document()
    etag = windows_target_registry_etag(document)
    headers = {
        "ETag": f'"{etag}"',
        "Cache-Control": "public, max-age=86400",
        "X-GRAF-Registry-Version": str(document["registry_version"]),
    }
    if if_none_match:
        candidates = {item.strip().strip('"').removeprefix("W/").strip('"') for item in if_none_match.split(",")}
        if etag in candidates or "*" in candidates:
            return Response(status_code=304, headers=headers)
    return JSONResponse({**document, "etag": etag}, headers=headers)
