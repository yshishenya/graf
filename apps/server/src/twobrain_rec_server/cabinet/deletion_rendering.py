from __future__ import annotations

from html import escape

from twobrain_rec_server.api.schemas import (
    ArtifactDeletionState,
    DeletionVerificationReport,
    LocalPurgeTask,
)
from twobrain_rec_server.cabinet.rendering_shared import (
    _base_path,
    _page_shell,
    _ui_state_text,
    _ui_text,
)
from twobrain_rec_server.cabinet.templates import render_template, trusted_component_html
from twobrain_rec_server.cabinet.view_models import AccountProfileView
from twobrain_rec_server.i18n import t


def render_deletion_report_page(
    meeting_title: str,
    report: DeletionVerificationReport,
    *,
    embedded: bool = False,
    profile: AccountProfileView | None = None,
    csrf_token: str | None = None,
    product_analytics_provider: dict[str, object] | None = None,
) -> str:
    content = _render_deletion_report_content(meeting_title, report, embedded=embedded)
    return _page_shell(
        t("Отчет удаления", "Deletion report"),
        content,
        embedded=embedded,
        profile=profile,
        csrf_token=csrf_token,
        product_analytics_provider=product_analytics_provider,
        content_source="deletion_report.content",
    )


def render_deletion_report_fragment(
    meeting_title: str,
    report: DeletionVerificationReport,
    *,
    embedded: bool = False,
) -> str:
    return render_template(
        "cabinet/fragments/deletion_report.html",
        content=trusted_component_html(
            _render_deletion_report_content(meeting_title, report, embedded=embedded),
            source="deletion_report.content",
        ),
    )


def _render_deletion_report_content(
    meeting_title: str,
    report: DeletionVerificationReport,
    *,
    embedded: bool,
) -> str:
    return render_template(
        "cabinet/pages/deletion_report_content.html",
        base_path=_base_path(embedded),
        meeting_title=meeting_title,
        overall_state_label=_ui_state_text(report.overall_state.value),
        bounded_copy=report.bounded_copy,
        bounded_copy_text=_ui_text(report.bounded_copy),
        artifact_band=trusted_component_html(
            _render_report_band(t("Файлы под контролем GRAF", "Files controlled by GRAF"), report.artifact_states),
            source="deletion_report.band",
        ),
        backup_band=trusted_component_html(
            _render_report_band(t("Резервные копии", "Backups"), [report.backup]),
            source="deletion_report.band",
        ),
        dependencies_band=trusted_component_html(
            _render_report_band(t("Внешние зависимости", "External dependencies"), report.dependencies),
            source="deletion_report.band",
        ),
        egress_limits_band=trusted_component_html(
            _render_report_band(t("Ограничения после выгрузки", "Post-export limits"), report.post_egress_limits),
            source="deletion_report.band",
        ),
        local_purge=trusted_component_html(_render_local_purge_tasks(report.local_purge), source="deletion_report.local_purge"),
        activity=trusted_component_html(_render_lifecycle_activity(report.activity), source="deletion_report.activity"),
        analytics_limits=t(
            "Аналитика продукта хранит только псевдонимизированные метаданные. GRAF удаляет только свои записи связи "
            "и пробелов (bridge и gap records); сводки у провайдеров, отчеты Яндекс Метрики по офлайн-конверсиям и "
            "уже выгруженные снимки дашбордов могут требовать отдельного ручного обращения к провайдеру и не считаются "
            "полным удалением везде.",
            "Product analytics stores only pseudonymized metadata. GRAF deletes only its own bridge and gap records; "
            "provider summaries, Yandex Metrika offline conversion reports, and previously exported dashboard snapshots "
            "may require a separate request to the provider and are not treated as complete deletion everywhere.",
        ),
    )


def _render_report_band(title: str, rows: list[ArtifactDeletionState]) -> str:
    rendered = "".join(_render_report_artifact_row(row) for row in rows)
    if not rendered:
        rendered = f'<div class="muted">{escape(_ui_text("No lifecycle rows yet."))}</div>'
    return f"""
      <div class="report-band">
        <h3>{escape(title)}</h3>
        <div class="state-list">{rendered}</div>
      </div>
    """


def _render_report_artifact_row(row: ArtifactDeletionState) -> str:
    reason = row.safe_reason or row.label
    if "agent_content_delivered" in reason:
        reason = "Delivered copies are outside GRAF control, including texts read by AI agents"
    return f"""
      <div class="state-row">
        <span><strong>{escape(_ui_text(row.label))}</strong><br><span class="muted">{escape(_ui_text(reason))}</span></span>
        <span class="chip {escape(row.state.value)}">{escape(_ui_state_text(row.state.value))}</span>
      </div>
    """


def _render_local_purge_tasks(tasks: list[LocalPurgeTask]) -> str:
    if not tasks:
        return f'<div class="muted">{escape(_ui_text("No local purge acknowledgement has been received yet."))}</div>'
    return '<div class="state-list">' + "".join(_render_local_purge_task(task) for task in tasks) + "</div>"


def _render_local_purge_task(task: LocalPurgeTask) -> str:
    return f"""
      <div class="state-row">
        <span><strong>{escape(_ui_text(task.task_type.value))}</strong><br><span class="muted">{escape(_ui_text(task.safe_reason or "metadata only"))}</span></span>
        <span class="chip {escape(task.state.value)}">{escape(_ui_state_text(task.state.value))}</span>
      </div>
    """


def _render_lifecycle_activity(activity: list) -> str:
    if not activity:
        return f'<div class="muted">{escape(_ui_text("No lifecycle activity yet."))}</div>'
    rows = "".join(
        f"""
        <div class="state-row">
          <span><strong>{escape(_ui_text(item.event_type))}</strong><br><span class="muted">{escape(_ui_text(item.actor_label))} · {escape(_ui_text(item.safe_reason or "metadata only"))}</span></span>
          <span class="chip {escape(item.outcome)}">{escape(_ui_state_text(item.outcome))}</span>
        </div>
        """
        for item in activity
    )
    return f'<div class="state-list">{rows}</div>'


def render_deletion_index(rows, *, page, has_more, embedded, profile, csrf_token):
    base_path = "/desktop" if embedded else ""
    content = render_template(
        "cabinet/pages/deletion_index_content.html", rows=rows, page=page, has_more=has_more,
        base_path=base_path,
    )
    return _page_shell(t("Отчеты об удалении", "Deletion reports"), content, embedded=embedded, profile=profile, csrf_token=csrf_token,
                       content_source="deletion_index.content")
