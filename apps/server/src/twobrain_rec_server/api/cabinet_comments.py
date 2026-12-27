from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import (
    JSONResponse,
    Response,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from twobrain_rec_server.api.cabinet import (
    DeviceDependency,
    PrincipalDependency,
    TenantDependency,
    WebCSRFDependency,
    _recipient_share_access_proof,
)
from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.auth.context import AuthenticatedPrincipal, DeviceContext, TenantScope
from twobrain_rec_server.cabinet import comments as discussion
from twobrain_rec_server.cabinet.access import (
    decide_meeting_access,
    grant_view,
)
from twobrain_rec_server.db.models import (
    MeetingShareGrant,
)
from twobrain_rec_server.db.tenant_context import (
    TenantDatabaseContext,
    apply_tenant_context,
)
from twobrain_rec_server.i18n import t
from twobrain_rec_server.processing.fences import (
    lock_meeting_fence,
)

router = APIRouter(prefix="/api/v1", tags=["cabinet"])

async def comment_context(
    request: Request,
    meeting_id: UUID,
    workspace_id: UUID | None = None,
    tenant_scope: TenantScope = TenantDependency,
    principal: AuthenticatedPrincipal = PrincipalDependency,
    device: DeviceContext = DeviceDependency,
):
    factory = getattr(request.app.state, "db_sessionmaker", None)
    if factory is None:
        raise ProblemDetail(
            status=503,
            code="cabinet_store_unavailable",
            title="Cabinet store unavailable",
        )
    owner_workspace = workspace_id or tenant_scope.workspace_id
    proof = None
    if owner_workspace != tenant_scope.workspace_id:
        proof = await _recipient_share_access_proof(
            request, recipient_scope=tenant_scope, owner_workspace_id=owner_workspace
        )
    async with factory() as session:
        await apply_tenant_context(
            session,
            TenantDatabaseContext(
                organization_id=tenant_scope.organization_id,
                workspace_id=owner_workspace,
                user_id=principal.user_id,
                context_kind="request",
            ),
        )
        meeting = await lock_meeting_fence(
            session, workspace_id=owner_workspace, meeting_id=meeting_id
        )
        if meeting is None:
            discussion.problem(404, "meeting_not_found")
        decision = await decide_meeting_access(
            session,
            meeting,
            workspace_id=owner_workspace,
            viewer_user_id=principal.user_id,
            recipient_proof=proof,
        )
        if not decision.can_view or not decision.can_view_full_meeting:
            discussion.problem(404, "meeting_not_found")
        async with discussion.comment_reader_context(session, meeting, decision, principal.user_id):
            yield session, meeting, decision, principal.user_id


CommentContext = Depends(comment_context)


@router.get("/cabinet/meetings/{meeting_id}/comments")
async def list_meeting_comments(
    source_segment_ids: Annotated[list[UUID] | None, Query(max_length=100)] = None,
    status: Literal["open", "resolved", "all"] = "open",
    author_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    context=CommentContext,
):
    db, meeting, decision, user = context
    media = await discussion.current_media(db, meeting)
    page = await discussion.list_comments(
        db,
        meeting.id,
        media.id,
        decision,
        user,
        status=status,
        author_id=author_id,
        source_segment_ids=source_segment_ids,
        limit=limit,
        cursor=cursor,
    )
    return JSONResponse(page, headers={"Cache-Control": "no-store"})


@router.get("/cabinet/meetings/{meeting_id}/comment-mention-candidates")
async def meeting_comment_mentions(
    q: Annotated[str, Query(max_length=100)] = "", context=CommentContext
):
    db, meeting, decision, user = context
    discussion.require_write(decision)
    return JSONResponse(
        await discussion.mention_candidates(db, meeting, q),
        headers={"Cache-Control": "no-store"},
    )


@router.get("/cabinet/meetings/{meeting_id}/comments/{comment_id}")
async def get_meeting_comment(comment_id: UUID, context=CommentContext):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    target = row if row.parent_id else None
    if row.parent_id:
        row = await discussion.find_comment(db, meeting, row.parent_id)
    result = await discussion.comment_view(db, row, decision, user, with_replies=True)
    if target is not None and not any(reply["id"] == str(target.id) for reply in result["replies"]):
        # Keep a bounded first page and the explicitly linked reply. Resume
        # before the displaced reply so following pages never lose siblings.
        result["replies"] = result["replies"][:49]
        last = result["replies"][-1]
        result["next_reply_cursor"] = f"{last['created_at']}|{last['id']}"
        result["replies"].append(await discussion.comment_view(db, target, decision, user))
    return JSONResponse(
        result,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/cabinet/meetings/{meeting_id}/comments/{comment_id}/replies")
async def list_meeting_comment_replies(
    comment_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    context=CommentContext,
):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    if row.parent_id:
        discussion.problem(422, "comment_root_required")
    return JSONResponse(
        await discussion.list_comments(
            db,
            meeting.id,
            row.media_revision_id,
            decision,
            user,
            parent_id=row.id,
            limit=limit,
            cursor=cursor,
        ),
        headers={"Cache-Control": "no-store"},
    )


@router.post(
    "/cabinet/meetings/{meeting_id}/comments",
    dependencies=[WebCSRFDependency],
    status_code=201,
)
async def create_meeting_comment(
    payload: discussion.CreateComment, context=CommentContext
):
    db, meeting, decision, user = context
    row = await discussion.create_comment(db, meeting, decision, user, payload)
    result = await discussion.comment_view(db, row, decision, user, with_replies=True)
    await db.commit()
    return JSONResponse(result, status_code=201, headers={"Cache-Control": "no-store"})


@router.post(
    "/cabinet/meetings/{meeting_id}/comments/{comment_id}/replies",
    dependencies=[WebCSRFDependency],
    status_code=201,
)
async def reply_meeting_comment(
    comment_id: UUID, payload: discussion.ReplyComment, context=CommentContext
):
    db, meeting, decision, user = context
    parent = await discussion.find_comment(db, meeting, comment_id)
    row = await discussion.create_comment(
        db, meeting, decision, user, payload, parent=parent
    )
    result = await discussion.comment_view(db, row, decision, user)
    await db.commit()
    return JSONResponse(result, status_code=201, headers={"Cache-Control": "no-store"})


@router.patch(
    "/cabinet/meetings/{meeting_id}/comments/{comment_id}",
    dependencies=[WebCSRFDependency],
)
async def edit_meeting_comment(
    comment_id: UUID, payload: discussion.EditComment, context=CommentContext
):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    await discussion.edit_comment(db, meeting, decision, user, row, payload)
    result = await discussion.comment_view(
        db, row, decision, user, with_replies=row.parent_id is None
    )
    await db.commit()
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.delete(
    "/cabinet/meetings/{meeting_id}/comments/{comment_id}",
    dependencies=[WebCSRFDependency],
    status_code=204,
)
async def delete_meeting_comment(
    comment_id: UUID, payload: discussion.VersionInput, context=CommentContext
):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    await discussion.delete_comment(
        db, meeting, decision, user, row, payload.expected_version
    )
    await db.commit()
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.put(
    "/cabinet/meetings/{meeting_id}/comments/{comment_id}/resolution",
    dependencies=[WebCSRFDependency],
)
async def resolve_meeting_comment(
    comment_id: UUID, payload: discussion.ResolutionInput, context=CommentContext
):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    await discussion.resolve_comment(db, decision, user, row, payload)
    result = await discussion.comment_view(db, row, decision, user, with_replies=True)
    await db.commit()
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.put(
    "/cabinet/meetings/{meeting_id}/comments/{comment_id}/reaction",
    dependencies=[WebCSRFDependency],
)
async def react_meeting_comment(
    comment_id: UUID, payload: discussion.ReactionInput, context=CommentContext
):
    db, meeting, decision, user = context
    row = await discussion.find_comment(db, meeting, comment_id)
    await discussion.react(db, decision, user, row, payload)
    result = await discussion.comment_view(
        db, row, decision, user, with_replies=row.parent_id is None
    )
    await db.commit()
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


class CommentGrantPermissions(BaseModel):
    expected_version: Annotated[int | None, Field(ge=1)] = None
    model_config = ConfigDict(extra="forbid")
    can_comment: bool
    can_edit: bool
    content_scope: Literal["summary_only", "full_meeting"] | None = None


@router.patch(
    "/cabinet/meetings/{meeting_id}/shares/{grant_id}/permissions",
    dependencies=[WebCSRFDependency],
)
async def update_comment_grant_permissions(
    grant_id: UUID,
    payload: CommentGrantPermissions,
    context=CommentContext,
    device: DeviceContext = DeviceDependency,
):
    from twobrain_rec_server.cabinet.access import validate_comment_grant
    from twobrain_rec_server.cabinet.egress import record_egress_audit_event

    db, meeting, decision, user = context
    if not (decision.state == "owner" or decision.can_edit):
        discussion.problem(403, "comment_permission_forbidden")
    grant = await db.scalar(
        select(MeetingShareGrant)
        .where(
            MeetingShareGrant.id == grant_id,
            MeetingShareGrant.meeting_id == meeting.id,
            MeetingShareGrant.workspace_id == meeting.workspace_id,
            MeetingShareGrant.status == "active",
        )
        .with_for_update()
    )
    if grant is None:
        discussion.problem(404, "share_not_found")
    if payload.expected_version is not None and grant.publication_version != payload.expected_version:
        discussion.problem(409, "summary_link_changed")
    if grant.audience_type == "link":
        discussion.problem(422, "invalid_comment_permission")
    # An explicit role change includes granting the full meeting; a legacy
    # request cannot reach this endpoint without owner/editor authority.
    scope = payload.content_scope or (
        "full_meeting" if payload.can_comment or payload.can_edit else grant.content_scope
    )
    validate_comment_grant(
        decision,
        content_scope=scope,
        can_comment=payload.can_comment,
        can_edit=payload.can_edit,
    )
    grant.content_scope = scope
    if scope == "summary_only":
        grant.can_download = grant.can_export = False
    grant.publication_version += 1
    grant.can_comment = payload.can_comment
    grant.can_edit = payload.can_edit
    await record_egress_audit_event(
        db,
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        actor_user_id=user,
        device_id=device.device_id,
        event_type="share_updated",
        outcome="allowed",
        policy_reason="comment_permissions_updated",
        metadata={"share_grant_id": str(grant.id)},
    )
    await db.commit()
    return JSONResponse(
        grant_view(grant, display_name=t("Участник", "Participant")).model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )
