from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import exists, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
from twobrain_rec_server.billing.fair_use import appeal_persisted_review
from twobrain_rec_server.billing.refund_email import build_support_mailto, normalize_support_email
from twobrain_rec_server.billing.trial import merged_user_lineage
from twobrain_rec_server.cabinet.queries import get_account_profile_view
from twobrain_rec_server.cabinet.rendering_shared import _page_shell
from twobrain_rec_server.cabinet.templates import cabinet_html_response
from twobrain_rec_server.cabinet.user_time import format_user_datetime
from twobrain_rec_server.cabinet.web_routes.support import (
    PrincipalDependency,
    WebCSRFDependency,
    WebDbDependency,
    WebTenantDependency,
    _csrf_token_for_principal,
)
from twobrain_rec_server.db.models import FairUseReviewRecord, Workspace
from twobrain_rec_server.i18n import current_ui_lang, t
from twobrain_rec_server.product_analytics.browser_context import (
    build_request_browser_provider_context,
)

router = APIRouter(tags=["cabinet-web"])
FairUseResultQuery = Query(default=None, max_length=24, alias="result")

_REASON_LABELS = {
    "automated_bulk": "автоматизированная массовая обработка",
    "resale": "перепродажа или предоставление сервиса третьим лицам",
    "limit_circumvention": "обход технических ограничений",
    "security_abuse": "подозрение на злоупотребление безопасностью",
}
_REASON_LABELS_EN = {
    "automated_bulk": "automated bulk processing",
    "resale": "reselling or providing the service to third parties",
    "limit_circumvention": "circumventing technical limits",
    "security_abuse": "suspected security abuse",
}
_CAPABILITY_LABELS = {
    "server_processing": "обработка встреч",
    "storage": "хранилище",
    "exports": "экспорт данных",
}
_CAPABILITY_LABELS_EN = {
    "server_processing": "meeting processing",
    "storage": "storage",
    "exports": "data exports",
}
_STATE_LABELS = {
    "notice": "Проверка принята",
    "restricted": "Ограничение на проверке",
    "appealed": "Апелляция принята",
    "cleared": "Проверка завершена",
    "confirmed": "Основание подтверждено",
}
_STATE_LABELS_EN = {
    "notice": "Review opened",
    "restricted": "Restriction under review",
    "appealed": "Appeal received",
    "cleared": "Review completed",
    "confirmed": "Basis confirmed",
}


def _date_label(value: datetime) -> str:
    return format_user_datetime(value, show_zone=True)


def _review_view(row: FairUseReviewRecord, *, now: datetime, can_appeal: bool) -> dict[str, object]:
    review_by = row.review_by.astimezone(UTC)
    completed = row.state in {"cleared", "confirmed"}
    is_en = current_ui_lang() == "en"
    capability_labels = _CAPABILITY_LABELS_EN if is_en else _CAPABILITY_LABELS
    reason_labels = _REASON_LABELS_EN if is_en else _REASON_LABELS
    state_labels = _STATE_LABELS_EN if is_en else _STATE_LABELS
    return {
        "id": str(row.id),
        "capability": capability_labels.get(
            row.capability,
            t("одна из функций продукта", "one of the product features"),
        ),
        "reason_label": reason_labels.get(
            row.reason_code,
            t("доказуемая неперсональная эксплуатация", "verifiable non-personal usage"),
        ),
        "state_label": state_labels.get(
            row.state,
            t("Статус уточняется", "Checking status"),
        ),
        "review_by_label": _date_label(review_by),
        "review_completed": completed,
        "review_overdue": not completed and review_by <= now,
        "support_reference": f"FU-{row.id.hex[:12].upper()}",
        "can_appeal": can_appeal and row.state in {"notice", "restricted"},
        "appealed": row.state == "appealed",
    }


async def _render_fair_use_page(
    request: Request,
    *,
    embedded: bool,
    tenant_scope: TenantScope,
    principal: AuthenticatedPrincipal,
    db: AsyncSession | None,
    result: str | None = None,
) -> HTMLResponse:
    reviews: list[dict[str, object]] = []
    unavailable = db is None
    if db is not None:
        lineage = merged_user_lineage(principal.user_id)
        lineage_user_ids = set(await db.scalars(select(lineage.c.user_id)))
        lineage_user_ids.add(principal.user_id)
        rows = await db.scalars(
            select(FairUseReviewRecord)
            .where(
                or_(
                    FairUseReviewRecord.subject_user_id.in_(lineage_user_ids),
                    exists(
                        select(1).where(
                            Workspace.id == FairUseReviewRecord.workspace_id,
                            Workspace.owner_user_id == principal.user_id,
                            Workspace.kind.in_(("personal", "linked")),
                        )
                    ),
                ),
            )
            .order_by(FairUseReviewRecord.review_by.desc(), FairUseReviewRecord.created_at.desc())
        )
        now = datetime.now(UTC)
        reviews = [
            _review_view(row, now=now, can_appeal=row.subject_user_id in lineage_user_ids)
            for row in rows
        ]
        await db.commit()
    html = _page_shell(
        t("Проверка добросовестного использования", "Fair use review"),
        embedded=embedded,
        profile=await get_account_profile_view(db, tenant_scope) if db is not None else None,
        csrf_token=_csrf_token_for_principal(request, principal, tenant_scope=tenant_scope),
        product_analytics_provider=build_request_browser_provider_context(
            request,
            "fair_use",
            principal=principal,
            tenant_scope=tenant_scope,
            device_class="desktop_webview" if embedded else "browser",
        ),
        active_nav="settings",
        settings_active="fair-use",
        content_template="cabinet/pages/fair_use_content.html",
        reviews=reviews,
        unavailable=unavailable,
        fair_use_result={
            "appealed": t(
                "Апелляция принята. Она сохранена вместе с исходным сроком проверки.",
                "Appeal received. It has been recorded alongside the original review deadline.",
            ),
            "already_appealed": t(
                "Апелляция уже принята и находится на проверке.",
                "Your appeal has already been received and is under review.",
            ),
            "unavailable": t(
                "Проверка сейчас недоступна. Попробуйте позже.",
                "This review is currently unavailable. Please try again later.",
            ),
        }.get(result),
        support_email=normalize_support_email(request.app.state.settings.billing_support_email),
        support_mailto=build_support_mailto(request.app.state.settings.billing_support_email),
        appeal_base_path="/desktop/account/fair-use" if embedded else "/account/fair-use",
        back_href="/desktop/meetings" if embedded else "/meetings",
    )
    return cabinet_html_response(html)


@router.get("/account/fair-use", response_class=HTMLResponse, include_in_schema=False)
@router.get("/desktop/account/fair-use", response_class=HTMLResponse, include_in_schema=False)
async def fair_use_page(
    request: Request,
    result: str | None = FairUseResultQuery,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> HTMLResponse:
    return await _render_fair_use_page(
        request,
        embedded=request.url.path.startswith("/desktop/"),
        tenant_scope=tenant_scope,
        principal=principal,
        db=db,
        result=result,
    )


@router.post(
    "/account/fair-use/{review_id}/appeal",
    response_class=HTMLResponse,
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
@router.post(
    "/desktop/account/fair-use/{review_id}/appeal",
    response_class=HTMLResponse,
    include_in_schema=False,
    dependencies=[WebCSRFDependency],
)
async def fair_use_appeal(
    review_id: str,
    request: Request,
    tenant_scope: TenantScope = WebTenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    db: AsyncSession | None = WebDbDependency,
) -> RedirectResponse:
    if db is None:
        result = "unavailable"
    else:
        try:
            parsed_review_id = UUID(review_id)
        except ValueError:
            parsed_review_id = None
        try:
            existing, changed = (
                await appeal_persisted_review(
                    db, review_id=parsed_review_id, subject_user_id=principal.user_id,
                )
                if parsed_review_id is not None else (None, False)
            )
            if existing is None or existing.state in {"cleared", "confirmed"}:
                result = "unavailable"
            else:
                result = "appealed" if changed else "already_appealed"
            await db.commit()
        except (SQLAlchemyError, ValueError):
            await db.rollback()
            result = "unavailable"
    base = "/desktop/account/fair-use" if request.url.path.startswith("/desktop/") else "/account/fair-use"
    return RedirectResponse(f"{base}?result={result}", status_code=303)
