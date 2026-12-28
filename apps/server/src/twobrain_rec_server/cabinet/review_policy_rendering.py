from __future__ import annotations

from html import escape

from twobrain_rec_server.api.schemas import ArtifactEgressState, MeetingReviewResponse
from twobrain_rec_server.auth.csrf import CSRF_FORM_FIELD_NAME
from twobrain_rec_server.cabinet.rendering_shared import _base_path, _ui_state_text, _ui_text
from twobrain_rec_server.cabinet.templates import render_icon, render_template
from twobrain_rec_server.cabinet.user_time import format_user_datetime
from twobrain_rec_server.deletion.report import BOUNDED_DELETE_COPY
from twobrain_rec_server.i18n import t


def render_meeting_share_fragment(review: MeetingReviewResponse, *, share_workspace_id=None) -> str:
    return render_template(
        "cabinet/fragments/meeting_share.html",
        meeting_id=review.meeting.meeting_id,
        share=review.share,
        artifacts=review.artifacts,
        share_workspace_id=share_workspace_id,
    )


def _render_artifacts(review: MeetingReviewResponse) -> str:
    if not review.artifacts:
        return f'<div class="muted">{escape(_ui_text("No exportable artifacts yet."))}</div>'
    rows = "".join(_render_artifact_state(review, artifact) for artifact in review.artifacts)
    return f'<div class="state-list">{rows}</div>'


def _render_artifact_state(review: MeetingReviewResponse, artifact: ArtifactEgressState) -> str:
    label = escape(_ui_text(artifact.label))
    reason = (
        f'<span class="muted">{escape(_ui_text(artifact.reason))}</span>' if artifact.reason else ""
    )
    # Files are fetched in one place, the "Экспорт и файлы" dialog; this list only reports state.
    if artifact.state == "available" and artifact.artifact_class == "package":
        action = f'<span class="chip available">{escape(_ui_text("Export ready"))}</span>'
    else:
        action = f'<span class="chip {escape(artifact.state)}">{escape(_ui_state_text(artifact.state))}</span>'
    return f"""
      <div class="state-row">
        <span><strong>{label}</strong><br>{reason}</span>
        {action}
      </div>
    """


def _render_delete_action(review: MeetingReviewResponse) -> str:
    if review.governance.delete.state != "available":
        return ""
    return f"""
      <button type="button" class="meeting-action-item meeting-action-item--danger"
              role="menuitem" tabindex="-1" data-meeting-delete-dialog-open
              aria-haspopup="dialog" aria-controls="meeting-delete-dialog">
        <span class="meeting-action-item__icon">{render_icon("trash")}</span>
        <span class="meeting-action-item__body"><strong>{escape(t("Удалить встречу…", "Delete meeting…"))}</strong></span>
      </button>
    """


def _render_delete_confirmation(
    review: MeetingReviewResponse,
    *,
    embedded: bool,
    csrf_token: str | None,
) -> str:
    if review.governance.delete.state != "available":
        return ""
    request_action = f"{_base_path(embedded)}/{review.meeting.meeting_id}/deletion-requests"
    return f"""
      <dialog id="meeting-delete-dialog" class="delete-dialog" data-meeting-delete-dialog
              aria-labelledby="meeting-delete-title">
        <form method="post" action="{escape(request_action)}" data-meeting-delete-form>
          <input type="hidden" name="{CSRF_FORM_FIELD_NAME}" value="{escape(csrf_token or "")}">
          <input type="hidden" name="confirmation_boundary" value="{escape(BOUNDED_DELETE_COPY)}">
          <h2 id="meeting-delete-title" tabindex="-1" data-meeting-delete-dialog-title>{escape(t("Удалить встречу?", "Delete meeting?"))}</h2>
          <p>{escape(t("Встреча будет удалена из GRAF. Восстановить ее не получится.", "This meeting will be deleted from GRAF. This action cannot be undone."))}</p>
          <div class="dialog-actions">
            <button type="button" data-meeting-delete-dialog-cancel>{escape(t("Отмена", "Cancel"))}</button>
            <button type="submit" class="danger-button" data-meeting-delete-dialog-confirm>{escape(t("Удалить", "Delete"))}</button>
          </div>
        </form>
      </dialog>
    """


def _render_activity(review: MeetingReviewResponse) -> str:
    activity = review.activity
    if activity is None or not activity.items:
        return f'<div class="muted">{escape(_ui_text("No access activity yet."))}</div>'
    rows = "".join(
        f"""
        <div class="activity-item">
          <div class="state-row"><strong>{escape(_ui_text(item.event_type))}</strong><span class="chip {escape(item.outcome)}">{escape(_ui_state_text(item.outcome))}</span></div>
          <div class="muted">{escape(_ui_text(item.actor_label))} · {escape(format_user_datetime(item.created_at, show_zone=True))}</div>
        </div>
        """
        for item in activity.items[:6]
    )
    return f'<div class="activity-list">{rows}</div>'
