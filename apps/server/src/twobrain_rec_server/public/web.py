from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote_from_bytes, urlencode, urlparse
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from twobrain_rec_server.agent_access.providers import (
    build_cursor_deeplink,
    build_vscode_deeplink,
)
from twobrain_rec_server.config import Settings
from twobrain_rec_server.db.tenant_context import TenantDatabaseContext, apply_tenant_context
from twobrain_rec_server.public.analytics import (
    PUBLIC_ANALYTICS_CAPTURE_ENDPOINT,
    PUBLIC_ANALYTICS_CONSENT_VERSION,
    PUBLIC_ANALYTICS_RELAY_MAX_BYTES,
    PublicAnalyticsConsentRequired,
    PublicAnalyticsEventRejected,
    deliver_public_analytics_event,
    normalize_public_analytics_event,
    normalize_public_campaign_attribution,
    public_analytics_blocker,
    record_public_page_visit,
)
from twobrain_rec_server.public.content import (
    ARTICLE_GROUPS,
    GUIDE_PATH,
    GUIDES_PATH,
    HELP_PATH,
    ONE_SIDED_AUDIO_HELP,
    ONE_SIDED_AUDIO_PATH,
    PROTOCOL_GUIDE_PATH,
    PUBLIC_ARTICLES,
    PUBLIC_ARTICLES_BY_PATH,
    PUBLIC_CONTENT_PAGES,
    PUBLISHED_CONTENT_PATHS,
    QUALITY_GUIDE_PATH,
    ZOOM_GUIDE_PATH,
    ContentSection,
    content_for_section,
)
from twobrain_rec_server.public.macos_installer import load_macos_installer
from twobrain_rec_server.public.offers import build_public_offer_view
from twobrain_rec_server.public.templates import (
    DEFAULT_PUBLIC_BASE_URL,
    public_template_response,
    record_public_page_response,
)
from twobrain_rec_server.public.windows_feed import load_windows_release, load_windows_store_release

router = APIRouter(tags=["public-web"])
logger = logging.getLogger(__name__)
PUBLIC_WEB_DB_PHASE_TIMEOUT_SECONDS = 0.25
LANDING_AUTORECORD_PRIORITY = (
    "Zoom",
    "Yandex Telemost",
    "VK Calls",
    "VK Teams",
    "MTS Link",
    "Kontur Talk",
    "TrueConf",
    "SaluteJazz",
    "Microsoft Teams new",
    "Telegram for macOS / Telegram Lite",
    "WhatsApp",
    "FaceTime",
    "Webex",
    "Discord",
    "Slack calls",
)
MEETING_TARGET_REGISTRY = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "migrations"
    / "data"
    / "0030_meeting_target_registry.json"
)
PUBLIC_WEB_CONTEXT_ID = UUID(int=0)
# Date of the last change of substance on each content page. Guides show the
# same date in their text and Article markup; keep the three in step.
PUBLIC_PAGE_LASTMOD = {
    GUIDES_PATH: "2026-12-26",
    GUIDE_PATH: "2026-10-10",
    PROTOCOL_GUIDE_PATH: "2026-11-01",
    QUALITY_GUIDE_PATH: "2026-10-02",
    ZOOM_GUIDE_PATH: "2026-10-27",
    HELP_PATH: "2026-10-07",
    ONE_SIDED_AUDIO_PATH: "2026-10-07",
    "/transcription": "2026-12-27",
    "/meeting-minutes": "2026-12-23",
    "/record-without-bot": "2026-12-23",
    **{article.path: article.modified for article in PUBLIC_ARTICLES},
}
RU_MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


def ru_date(iso_date: str) -> str:
    year, month, day = iso_date.split("-")
    return f"{int(day)} {RU_MONTHS[int(month) - 1]} {year}"


# IndexNow ownership proof (Yandex, Bing): a public file at the site root, like
# the Webmaster meta tag. It is served only on the approved production host.
PRODUCTION_HOST = "rec.2brain.pro"
INDEXNOW_KEY = "27e8a2beca1d56331d817f4fbfc93ab7"
PUBLIC_SEARCH_PAGES = {
    "/transcription": (
        "Транскрибация аудио и видео в текст по спикерам — GRAF",
        "Загрузите WAV, MP3, M4A или MP4 в браузере, и GRAF переведёт запись разговора в текст по спикерам с таймкодами. Приложение ставить не нужно.",
    ),
    "/meeting-minutes": (
        "Протокол встречи из записи: итоги, решения и задачи — GRAF",
        "Как подготовить протокол встречи из аудио или видео: выделить решения, проверить задачи и договоренности по расшифровке в GRAF.",
    ),
    "/record-without-bot": (
        "Программа для записи онлайн-встреч без бота — GRAF",
        "Как записать онлайн-встречу без бота в списке участников, получить расшифровку по спикерам и итоги. Порядок работы и ограничения GRAF.",
    ),
}
PUBLIC_SITEMAP_PATHS = (
    "/download",
    "/help/mcp",
    "/privacy",
    "/cookies",
    "/terms",
    "/offer",
    "/analytics-consent",
    *PUBLISHED_CONTENT_PATHS,
    *PUBLIC_SEARCH_PAGES,
)

# Закрытый список коротких ссылок из внешних MCP-каталогов.
# Передают только безопасные UTM-метки на разрешенные публичные страницы GRAF
# и автоматически учитываются в анонимной воронке и атрибуции регистрации.
PUBLIC_CATALOG_REDIRECT_SOURCES: dict[str, str] = {
    "claude": "claude_directory",
    "claude-plugin": "claude_plugin",
    "chatgpt": "openai_directory",
    "mcp-registry": "mcp_registry",
    "cursor": "cursor_directory",
    "smithery": "smithery",
    "glama": "glama",
    "pulsemcp": "pulsemcp",
    "awesome": "awesome_mcp",
    "github": "github_mcp_plugin",
}
PUBLIC_CATALOG_REDIRECT_TARGETS: dict[str, str] = {
    "landing": "/",
    "download": "/download",
    "mcp": "/help/mcp",
}


@asynccontextmanager
async def public_web_db_session(request: Request):
    sessionmaker = getattr(request.app.state, "db_sessionmaker", None)
    if sessionmaker is None:
        yield None
        return
    session = sessionmaker()
    try:
        # Billing catalog is global, but PostgreSQL still requires the ordinary
        # request RLS context before reading it.
        # A zero UUID cannot match any tenant-owned row if this dependency is
        # ever extended with another query.
        try:
            async with asyncio.timeout(PUBLIC_WEB_DB_PHASE_TIMEOUT_SECONDS):
                await apply_tenant_context(
                    session,
                    TenantDatabaseContext(
                        organization_id=PUBLIC_WEB_CONTEXT_ID,
                        workspace_id=PUBLIC_WEB_CONTEXT_ID,
                        user_id=PUBLIC_WEB_CONTEXT_ID,
                    ),
                )
        except Exception:
            # Keep public pages renderable when the catalog database is down;
            # the offer builder will then fail closed without paid claims.
            yield None
            return
        yield session
    finally:
        try:
            async with asyncio.timeout(PUBLIC_WEB_DB_PHASE_TIMEOUT_SECONDS):
                await session.close()
        except Exception as exc:
            logger.warning("public database cleanup failed: error=%s", type(exc).__name__)


async def get_public_web_db_session(request: Request):
    async with public_web_db_session(request) as session:
        yield session


PublicWebDbDependency = Depends(get_public_web_db_session)


@lru_cache(maxsize=1)
def landing_autorecord_apps() -> tuple[str, ...]:
    registry = json.loads(MEETING_TARGET_REGISTRY.read_text(encoding="utf-8"))
    priority = {name: index for index, name in enumerate(LANDING_AUTORECORD_PRIORITY)}
    return tuple(
        sorted(
            (
                target["displayName"]
                for target in registry["targets"]
                if target["platform"] == "macos" and target["mode"] == "prompt_enabled"
            ),
            key=lambda name: (priority.get(name, len(priority)), name.casefold()),
        )
    )


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def public_landing_page(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    settings = getattr(request.app.state, "settings", Settings())
    public_offer = await build_public_offer_view(db, settings)
    autorecord_apps = landing_autorecord_apps()
    row_split = (len(autorecord_apps) + 1) // 2
    windows_store = load_windows_store_release()
    return await public_page_response(
        request,
        "public/landing.html",
        db=db,
        page_title="GRAF — запись и расшифровка звонков в любом приложении",
        analytics_path="/",
        start_url="/login?next=/meetings",
        download_url="/download",
        social_title="GRAF — запись звонков в любом приложении",
        social_description="Запишите разговор без бота и получите расшифровку по спикерам, итоги и следующие действия.",
        public_offer=public_offer,
        windows_store=windows_store,
        windows_available=bool(windows_store or load_windows_release()),
        autorecord_app_count=len(autorecord_apps),
        autorecord_app_rows=(autorecord_apps[:row_split], autorecord_apps[row_split:]),
        autorecord_apps=autorecord_apps,
    )


def detect_visitor_platform(request: Request) -> str:
    """Определяет ОС посетителя по User-Agent для подсветки нужной карточки загрузки."""
    ua = (request.headers.get("user-agent") or "").lower()
    if "windows" in ua or "win64" in ua or "wow64" in ua:
        return "windows"
    if "macintosh" in ua or "mac os x" in ua:
        return "macos"
    return "other"


@router.get("/download", response_class=HTMLResponse, include_in_schema=False)
async def public_download_page(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    # The card appears only for a manifest published next to the signed package;
    # see public/windows_feed.py for the fail-closed rules.
    windows_release = load_windows_release()
    # The Store card is switched on only by a confirmed publication (store.json).
    windows_store = load_windows_store_release()
    # Version and size come from the installer file itself; with no proof the
    # page says nothing about them (public/macos_installer.py).
    macos_installer = load_macos_installer()
    visitor_platform = detect_visitor_platform(request)
    windows_available = bool(windows_release or windows_store)
    preferred_platform = (
        "windows" if (visitor_platform == "windows" and windows_available) else "macos"
    )
    return await public_page_response(
        request,
        "public/download.html",
        db=db,
        page_title=(
            "Скачать GRAF для macOS и Windows — запись звонков без бота"
            if windows_available
            else "Скачать GRAF для macOS — запись звонков без бота"
        ),
        analytics_path="/download",
        start_url="/login?next=/meetings",
        windows_release=windows_release,
        windows_store=windows_store,
        macos_installer=macos_installer,
        visitor_platform=visitor_platform,
        preferred_platform=preferred_platform,
    )


@router.get(GUIDES_PATH, response_class=HTMLResponse, include_in_schema=False)
async def public_guides(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    return await public_page_response(
        request,
        "public/guides.html",
        db=db,
        page_title="Руководства по записи и итогам встреч — GRAF",
        social_description="Как записать и расшифровать встречу, провести интервью или ответить клиенту. Примеры диалогов, сценарии звонков и шаблоны Word от редакции GRAF.",
        guides=content_for_section(ContentSection.GUIDES),
        article_groups=ARTICLE_GROUPS,
    )


@router.get(GUIDE_PATH, response_class=HTMLResponse, include_in_schema=False)
async def public_mac_meeting_guide(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    return await public_page_response(
        request,
        "public/mac_meeting_guide.html",
        db=db,
        related_contents=tuple(page for page in PUBLIC_CONTENT_PAGES if page.path not in (GUIDE_PATH, ZOOM_GUIDE_PATH)),
        page_title="Как записать встречу на Mac без бота и получить итоги — GRAF",
        social_description="Как проверить запись обеих сторон на Mac и получить расшифровку с итогами. Пошаговая подготовка и ограничения GRAF.",
    )


@router.get(PROTOCOL_GUIDE_PATH, response_class=HTMLResponse, include_in_schema=False)
async def public_meeting_protocol_guide(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    return await public_page_response(
        request,
        "public/meeting_protocol_guide.html",
        related_contents=tuple(page for page in PUBLIC_CONTENT_PAGES if page.path not in (PROTOCOL_GUIDE_PATH, ZOOM_GUIDE_PATH)),
        db=db,
        page_title="Протокол встречи из записи: пример решений и задач — GRAF",
        social_description="Как превратить расшифровку в протокол встречи: учебный диалог, пример решений и задач, шаблон и проверка ответственных, сроков и договоренностей.",
    )


@router.get(QUALITY_GUIDE_PATH, response_class=HTMLResponse, include_in_schema=False)
async def public_transcription_quality_guide(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    return await public_page_response(
        request,
        "public/transcription_quality_guide.html",
        db=db,
        related_contents=tuple(page for page in PUBLIC_CONTENT_PAGES if page.path not in (QUALITY_GUIDE_PATH, ZOOM_GUIDE_PATH)),
        page_title="Как проверить качество расшифровки встречи — GRAF",
        social_description="Как сверить расшифровку с записью: спикеры, имена, числа, отрицания и решения. Учебные примеры, порядок проверки и чеклист перед отправкой итогов.",
    )


@router.get(ZOOM_GUIDE_PATH, response_class=HTMLResponse, include_in_schema=False)
async def public_zoom_recording_guide(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    return await public_page_response(
        request,
        "public/zoom_recording_guide.html",
        db=db,
        anonymous_only=True,
        page_title="Как расшифровать запись Zoom в текст — GRAF",
        social_description="Найдите запись Zoom, выберите M4A или MP4 с голосами участников и загрузите в GRAF. Пошаговая инструкция, проверка результата и частые ошибки.",
    )


async def public_article(request: Request) -> HTMLResponse:
    article = PUBLIC_ARTICLES_BY_PATH[request.url.path]
    group = next(group for group in ARTICLE_GROUPS.values() if article in group)
    return public_template_response(
        request,
        article.template,
        windows_store=load_windows_store_release(),
        # The articles name Windows only while a Windows release is confirmed.
        platforms="на Mac или Windows" if load_windows_release() or load_windows_store_release() else "на Mac",
        article=article,
        published_text=ru_date(article.published),
        modified_text=ru_date(article.modified),
        related_contents=tuple(other for other in group if other is not article),
        page_title=article.page_title,
        social_description=article.description,
    )


for _article in PUBLIC_ARTICLES:
    router.get(_article.path, response_class=HTMLResponse, include_in_schema=False)(public_article)


@router.get(HELP_PATH, response_class=HTMLResponse, include_in_schema=False)
async def public_help(request: Request) -> HTMLResponse:
    return public_template_response(
        request,
        "public/help.html",
        page_title="Помощь с записью на Mac — GRAF",
        social_description="Что проверить, если в записи встречи на Mac отсутствует ваш голос или голос собеседника: источники звука, разрешения и границы диагностики.",
        help_pages=content_for_section(ContentSection.HELP),
        agent_access_enabled=request.app.state.settings.agent_access_enabled,
    )


@router.get("/go/{channel}", include_in_schema=False)
async def public_catalog_redirect(
    channel: str,
    to: str = Query(default="landing"),
) -> RedirectResponse:
    source = PUBLIC_CATALOG_REDIRECT_SOURCES.get(channel.strip().lower())
    target_path = PUBLIC_CATALOG_REDIRECT_TARGETS.get(to.strip().lower())
    if source is None or target_path is None:
        raise HTTPException(status_code=404, detail="Not Found")
    query = urlencode(
        {
            "utm_source": source,
            "utm_medium": "mcp_directory",
            "utm_campaign": "graf_mcp",
        }
    )
    return RedirectResponse(
        url=f"{target_path}?{query}",
        status_code=302,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/help/mcp", response_class=HTMLResponse, include_in_schema=False)
async def public_mcp_help(request: Request) -> HTMLResponse:
    settings = request.app.state.settings
    base = str(settings.public_base_url or request.base_url).rstrip("/")
    server_url = f"{base}/mcp"
    support_email = settings.billing_support_email or "support@2brain.pro"
    claude_directory_url = str(
        settings.agent_access_claude_directory_url or "https://claude.ai/directory/graf"
    ).strip()
    windows_available = bool(load_windows_release() or load_windows_store_release())
    return public_template_response(
        request,
        "public/mcp_help.html",
        page_title="Подключение ИИ-агентов (MCP) / GRAF MCP Setup — GRAF",
        social_description="Как подключить GRAF к Claude, ChatGPT, Codex, Cursor, VS Code, Raycast и Windsurf по протоколу MCP с входом через OAuth 2.1.",
        server_url=server_url,
        plugin_repo_url=str(settings.agent_access_plugin_repo_url),
        claude_directory_url=claude_directory_url,
        cursor_deeplink=build_cursor_deeplink(server_url),
        vscode_deeplink=build_vscode_deeplink(server_url),
        windows_available=windows_available,
        support_email=support_email,
    )


@router.get(ONE_SIDED_AUDIO_PATH, response_class=HTMLResponse, include_in_schema=False)
async def public_one_sided_audio_help(request: Request) -> HTMLResponse:
    return public_template_response(
        request,
        "public/one_sided_audio_help.html",
        page_title=ONE_SIDED_AUDIO_HELP.title + " — GRAF",
        social_description=ONE_SIDED_AUDIO_HELP.summary,
        related_contents=tuple(page for page in PUBLIC_CONTENT_PAGES if page.path != ZOOM_GUIDE_PATH),
    )


@router.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
async def public_privacy_page(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    return await public_page_response(
        request,
        "public/privacy.html",
        db=db,
        page_title="Политика обработки персональных данных GRAF",
    )


@router.get("/privacy/extension", response_class=HTMLResponse, include_in_schema=False)
async def public_extension_privacy_page(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    return await public_page_response(
        request,
        "public/privacy_extension.html",
        db=db,
        page_title="Политика конфиденциальности GRAF Meeting Bridge",
    )


@router.get("/cookies", response_class=HTMLResponse, include_in_schema=False)
async def public_cookies_page(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    return await public_page_response(
        request,
        "public/cookies.html",
        db=db,
        page_title="Политика cookies GRAF",
    )


@router.get("/terms", response_class=HTMLResponse, include_in_schema=False)
async def public_terms_page(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    return await public_page_response(
        request,
        "public/terms.html",
        db=db,
        page_title="Условия использования GRAF",
    )


@router.get("/offer", response_class=HTMLResponse, include_in_schema=False)
async def public_offer_page(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    settings = getattr(request.app.state, "settings", Settings())
    return await public_page_response(
        request,
        "public/offer.html",
        db=db,
        page_title="Условия оплаты и возврата GRAF",
        public_offer=await build_public_offer_view(db, settings),
    )


@router.get("/analytics-consent", response_class=HTMLResponse, include_in_schema=False)
async def public_analytics_consent_page(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    return await public_page_response(
        request,
        "public/analytics_consent.html",
        db=db,
        page_title="Как GRAF использует аналитику",
    )


@router.get("/transcription", response_class=HTMLResponse, include_in_schema=False)
@router.get("/meeting-minutes", response_class=HTMLResponse, include_in_schema=False)
@router.get("/record-without-bot", response_class=HTMLResponse, include_in_schema=False)
async def public_search_page(
    request: Request,
    db: AsyncSession | None = PublicWebDbDependency,
) -> HTMLResponse:
    title, description = PUBLIC_SEARCH_PAGES[request.url.path]
    return await public_page_response(
        request,
        "public/search_guide.html",
        db=db,
        anonymous_only=True,
        page_title=title,
        social_description=description,
        guide_path=request.url.path,
        related_pages=PUBLIC_SEARCH_PAGES,
        windows_available=bool(load_windows_release() or load_windows_store_release()),
    )


async def public_page_response(
    request: Request,
    template_name: str,
    *,
    db: AsyncSession | None = None,
    anonymous_only: bool = False,
    **context: Any,
) -> HTMLResponse:
    """Render one public page, count the visit and keep its campaign labels.

    Anonymous-only content counts the current request without campaign storage.

    Three rules meet here and none of them may break the other two (FR-009,
    FR-014, FR-058):

    * the page is rendered before measurement;
    * the anonymous database write has a short budget and ordinary failures do
      not prevent returning the page; a timeout leaves an uncertain count;
    * the campaign labels of the visit are stored in a session cookie, so they
      survive the move between public pages and are readable by the registration
      path through :func:`read_public_visit_attribution`.
    """
    # Every public page may link to the confirmed Store listing.
    if "windows_store" not in context:
        context["windows_store"] = load_windows_store_release()
    response = public_template_response(request, template_name, **context)
    if anonymous_only:
        attribution = normalize_public_campaign_attribution(
            request.query_params, referrer=request.headers.get("referer")
        )
        await record_public_page_visit(db, request, attribution=attribution)
        return response
    return await record_public_page_response(request, response, db=db)


@router.post("/analytics/public-consent", include_in_schema=False)
async def public_consent_choice(request: Request) -> JSONResponse:
    from twobrain_rec_server.public.consent import ChoiceRejected, control_choice

    def response(value, status=200):
        return JSONResponse(value, status_code=status, headers={"Cache-Control": "no-store"})

    # The public canonical origin is configured independently of forwarded Host.
    if request.headers.get("origin") != _public_base_url(request):
        return response({"accepted": False, "reason": "cross_origin"}, 403)
    try:
        async with asyncio.timeout(6):
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > 1024:
                    raise ChoiceRejected("payload_too_large")
                body.extend(chunk)
            try:
                payload = json.loads(body)
            except (TypeError, ValueError):
                raise ChoiceRejected("invalid_json") from None
            settings = request.app.state.settings
            result = await control_choice(request.app.state.db_sessionmaker, settings, payload)
            return response(result)
    except ChoiceRejected as error:
        return response({"accepted": False, "reason": str(error)}, error.status)
    except Exception:
        return response({"accepted": False, "reason": "choice_unavailable"}, 503)


@router.post(PUBLIC_ANALYTICS_CAPTURE_ENDPOINT, include_in_schema=False)
async def public_analytics_event(request: Request) -> JSONResponse:
    """Relay one consented public page event to PostHog (FR-004, FR-006, FR-058).

    The browser gate refuses to send after a refusal; this route repeats the same
    decision on the server, because a gate that lives only in the browser can be
    bypassed. The response never depends on the provider: an unreachable or
    unconfigured counter is reported in the body and the page is unaffected.
    """
    settings = getattr(request.app.state, "settings", Settings())
    if not settings.public_analytics_enabled:
        return JSONResponse(
            {"accepted": False, "reason": "public_measurement_disabled"},
            status_code=403,
        )
    if settings.public_analytics_consent_copy_version != PUBLIC_ANALYTICS_CONSENT_VERSION:
        return JSONResponse(
            {"accepted": False, "reason": "consent_revision_mismatch"}, status_code=403,
        )
    if not _same_origin_request(request):
        return JSONResponse({"accepted": False, "reason": "cross_origin"}, status_code=403)
    body = await request.body()
    if len(body) > PUBLIC_ANALYTICS_RELAY_MAX_BYTES:
        return JSONResponse({"accepted": False, "reason": "payload_too_large"}, status_code=413)
    try:
        payload = json.loads(body or b"{}")
    except (TypeError, ValueError):
        return JSONResponse({"accepted": False, "reason": "invalid_json"}, status_code=400)
    try:
        event = normalize_public_analytics_event(payload)
    except PublicAnalyticsConsentRequired:
        return JSONResponse(
            {"accepted": False, "reason": "optional_consent_not_granted"},
            status_code=403,
        )
    except PublicAnalyticsEventRejected as exc:
        return JSONResponse({"accepted": False, "reason": str(exc)}, status_code=400)
    blocker = public_analytics_blocker(settings, event["page_path"])
    if blocker:
        return JSONResponse({"accepted": False, "reason": blocker}, status_code=403)
    from twobrain_rec_server.public.consent import send_consented_event
    delivery = await send_consented_event(request.app.state.db_sessionmaker, settings, event,
                                         sender=deliver_public_analytics_event)
    return JSONResponse({"accepted": True, "delivery": delivery}, status_code=202)


def _same_origin_request(request: Request) -> bool:
    """Refuse a relay call made by a page of another site."""
    origin = request.headers.get("origin")
    if not origin:
        return True
    origin_host = urlparse(origin).netloc.lower()
    if not origin_host:
        return False
    request_host = urlparse(str(request.base_url)).netloc.lower()
    return bool(request_host) and origin_host == request_host


def _public_base_url(request: Request) -> str:
    settings = getattr(request.app.state, "settings", Settings())
    return str(settings.public_base_url or DEFAULT_PUBLIC_BASE_URL).rstrip("/")


@router.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
async def public_robots(request: Request) -> PlainTextResponse:
    base_url = _public_base_url(request)
    return PlainTextResponse(f"User-agent: *\nAllow: /\nSitemap: {base_url}/sitemap.xml\n")


LLMS_TXT_HEAD = """# GRAF

> GRAF («ГРАФ») — приложение для {systems}. Оно записывает встречи без бота и готовит расшифровку по спикерам с таймкодами, краткий итог, решения и следующие действия.
{store_name}
## Факты
- Системы: macOS 14.5 и новее (Apple Silicon и Intel){windows}.
- Запись: системный звук компьютера и микрофон, бот в звонок не подключается. Запись идёт без интернета, для обработки нужен интернет.
- Готовую аудио- или видеозапись можно загрузить в браузере.
- Одна запись — до 4 часов.
- Пробный период 7 дней без карты, 500 МБ хранения. В платной подписке 5 ГБ.
- Качество расшифровки зависит от звука; итоги нужно проверять по записи.

## Страницы
"""


@router.get("/llms.txt", response_class=PlainTextResponse, include_in_schema=False)
async def public_llms_txt(request: Request) -> PlainTextResponse:
    base_url = _public_base_url(request)
    pages = [
        ("Официальный сайт GRAF", "/"),
        ("Скачать GRAF", "/download"),
        ("Подключение ИИ-агентов (MCP)", "/help/mcp"),
        ("Расшифровка аудио и видео", "/transcription"),
        ("Протокол встречи из записи", "/meeting-minutes"),
        ("Запись онлайн-встреч без бота", "/record-without-bot"),
        *((page.title, page.path) for page in (*PUBLIC_CONTENT_PAGES, *PUBLIC_ARTICLES)),
        ("Оплата и возврат", "/offer"),
    ]
    store = load_windows_store_release()
    windows = bool(store or load_windows_release())
    head = LLMS_TXT_HEAD.format(
        systems="macOS и Windows (бета)" if windows else "macOS",
        store_name=f"\nВ Microsoft Store приложение называется [GRAF.REC]({store.store_url}).\n" if store else "",
        windows="; бета для Windows 10 и 11, 64-бит" if windows else "",
    )
    return PlainTextResponse(head + "".join(f"- [{title}]({base_url}{path})\n" for title, path in pages))


@router.get(f"/{INDEXNOW_KEY}.txt", response_class=PlainTextResponse, include_in_schema=False)
async def public_indexnow_key(request: Request) -> PlainTextResponse:
    if request.url.hostname != PRODUCTION_HOST:
        return PlainTextResponse("Not Found", status_code=404)
    return PlainTextResponse(INDEXNOW_KEY)


@router.get("/sitemap.xml", include_in_schema=False)
async def public_sitemap(request: Request) -> Response:
    base_url = _public_base_url(request)
    locations = ("/", *PUBLIC_SITEMAP_PATHS)
    entries = []
    for path in locations:
        modified = PUBLIC_PAGE_LASTMOD.get(path)
        lastmod = f"<lastmod>{modified}</lastmod>" if modified is not None else ""
        entries.append(f"<url><loc>{base_url}{path}</loc>{lastmod}</url>")
    urls = "".join(entries)
    return Response(
        f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',
        media_type="application/xml",
    )


class _PublicSlashRedirect:
    def __init__(self, path: str) -> None:
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # A relative Location preserves the scheme at the browser, before TLS termination.
        root_path = scope.get("root_path", "").strip("/")
        target = f"/{root_path}{self.path}" if root_path else self.path
        query = scope["query_string"]
        if query:
            target += "?" + quote_from_bytes(query, safe="!$&'()*+,;=:/?@%[]")
        await RedirectResponse(target)(scope, receive, send)


# A Starlette ASGI route preserves the automatic redirect for every HTTP method.
router.routes.extend(
    Route(f"{path}/", _PublicSlashRedirect(path), include_in_schema=False)
    for path in PUBLIC_SITEMAP_PATHS
)
