from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Any

from jinja2 import Environment
from markupsafe import Markup
from starlette.responses import HTMLResponse

from twobrain_rec_server.cabinet.user_time import (
    display_timezone_name,
    format_user_datetime,
    time_reload_allowed,
    timezone_options,
    user_time_element,
    viewer_time_context,
)
from twobrain_rec_server.cabinet.view_models import format_duration
from twobrain_rec_server.domain.languages import (
    current_ui_lang,
    current_ui_locale,
    current_ui_locale_mode,
    summary_language_options,
    transcription_language_label,
    transcription_language_options,
)
from twobrain_rec_server.i18n import js_i18n_json, t, t_plural
from twobrain_rec_server.templates import (
    html_response,
    package_path,
    render_template_from,
    template_environment,
)

CABINET_STATIC_URL = "/static/cabinet"
PUBLIC_STATIC_URL = "/static/public"

TRUSTED_HTML_SOURCES = frozenset(
    {
        "auth.desktop_complete",
        "auth.shell",
        "cabinet.shell",
        "meeting_list.delete_dialog",
        "meeting_list.manual_upload",
        "meeting_list.onboarding_quickstart",
        "meeting_list.region",
        "meeting_list.rows",
        "meeting_list.upcoming_recurring",
        "meeting_detail.access_chip",
        "meeting_detail.access_summary",
        "meeting_detail.activity",
        "meeting_detail.artifacts",
        "meeting_detail.calendar_context",
        "meeting_detail.calendar_context_chooser",
        "meeting_detail.content",
        "meeting_detail.content_export_dialog",
        "meeting_detail.delete_confirmation",
        "meeting_detail.empty_transcript",
        "meeting_detail.governance",
        "meeting_detail.outcomes",
        "meeting_detail.playback",
        "public_reader.playback",
        "public_reader.transcript",
        "meeting_detail.revision_status",
        "meeting_detail.share_panel",
        "meeting_detail.speaker_lanes",
        "meeting_detail.top_actions",
        "meeting_detail.transcript",
        "deletion_report.activity",
        "deletion_report.band",
        "deletion_report.content",
        "deletion_index.content",
        "deletion_report.local_purge",
    }
)


def cabinet_template_dir() -> str:
    return package_path("twobrain_rec_server.cabinet", "templates")


def cabinet_static_dir() -> str:
    return package_path("twobrain_rec_server.cabinet", "static", "cabinet")


@lru_cache(maxsize=32)
def cabinet_static_asset_url(filename: str) -> str:
    path = Path(cabinet_static_dir(), filename)
    version = sha256(path.read_bytes()).hexdigest()[:12]
    return f"{CABINET_STATIC_URL}/{filename}?v={version}"


@lru_cache(maxsize=32)
def public_static_asset_url(filename: str) -> str:
    path = Path(package_path("twobrain_rec_server.public", "static", "public"), filename)
    version = sha256(path.read_bytes()).hexdigest()[:12]
    return f"{PUBLIC_STATIC_URL}/{filename}?v={version}"


def _cabinet_template_globals() -> dict[str, Any]:
    return {
        "_": t,
        "t": t,
        "t_plural": t_plural,
        "current_locale": current_ui_locale,
        "current_lang": current_ui_lang,
        "current_locale_mode": current_ui_locale_mode,
        "js_i18n_json": js_i18n_json,
        "transcription_language_options": transcription_language_options,
        "transcription_language_label": transcription_language_label,
        "summary_language_options": summary_language_options,
        "format_user_datetime": format_user_datetime,
        "format_duration": format_duration,
        "user_time_element": user_time_element,
        "display_timezone_name": display_timezone_name,
        "time_reload_allowed": time_reload_allowed,
        "viewer_time_context": viewer_time_context,
        "timezone_options": timezone_options,
        "cabinet_static_asset_url": cabinet_static_asset_url,
        "cabinet_static_url": CABINET_STATIC_URL,
        "public_static_asset_url": public_static_asset_url,
    }


def get_cabinet_templates() -> Environment:
    env = template_environment(cabinet_template_dir())
    if "_" not in env.globals:
        env.globals.update(_cabinet_template_globals())
    return env


def render_template(template_name: str, **context: Any) -> str:
    return render_template_from(
        get_cabinet_templates(),
        template_name,
        **context,
    )


def trusted_component_html(html: str, *, source: str) -> Markup:
    if source not in TRUSTED_HTML_SOURCES:
        raise ValueError(f"Unreviewed cabinet trusted HTML source: {source}")
    return Markup(html)


def render_icon(name: str, *, label: str | None = None) -> str:
    template = get_cabinet_templates().get_template("cabinet/components/icons.html")
    return str(template.module.icon(name, label))


def cabinet_html_response(
    html: str,
    *,
    status_code: int = 200,
    hx_request: bool = False,
) -> HTMLResponse:
    response = html_response(html, status_code=status_code)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    response.headers["Referrer-Policy"] = "no-referrer"
    if hx_request:
        response.headers["Vary"] = "HX-Request"
    return response
