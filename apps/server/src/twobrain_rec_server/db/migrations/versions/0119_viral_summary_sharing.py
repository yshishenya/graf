"""viral summary sharing: global auto-send mode, hide shared, dedup, and hardened RLS helpers

Revision ID: 0119_viral_summary_sharing
Revises: 0118_drop_github_support_legacy
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0119_viral_summary_sharing"
down_revision: str | None = "0118_drop_github_support_legacy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PG_FUNCTIONS = (
    "rec_viral_trusted_caller()",
    "rec_resolve_verified_user_by_email(text)",
    "rec_workspace_verified_emails(uuid, uuid)",
    "rec_resolve_user_display_names(uuid[])",
    "rec_count_pending_invitations_by_hashes(text[], timestamptz)",
    "rec_claim_pending_invitations_for_user(uuid, text[], timestamptz)",
    "rec_hide_shared_grant_for_recipient(uuid, uuid, uuid, timestamptz)",
    "rec_coordinate_autosend_dedup(uuid, uuid)",
    "rec_find_shared_parallel_grants(uuid, uuid, timestamptz, timestamptz, text, text[])",
)


def _is_postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    with op.batch_alter_table("summary_sharing_preferences") as batch:
        batch.add_column(
            sa.Column("auto_share_mode", sa.String(32), nullable=False, server_default="manual")
        )
        batch.add_column(sa.Column("auto_share_enabled_at", sa.DateTime(timezone=True)))
        batch.add_column(
            sa.Column(
                "viral_copy_footer_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )

    with op.batch_alter_table("meeting_share_grants") as batch:
        batch.add_column(sa.Column("hidden_by_recipient_at", sa.DateTime(timezone=True)))

    with op.batch_alter_table("summary_delivery_batches") as batch:
        batch.add_column(sa.Column("dedup_key", sa.String(128)))
        batch.add_column(sa.Column("suppressed_by_batch_id", sa.Uuid()))
        batch.add_column(sa.Column("suppressed_by_sender_name", sa.String(160)))

    op.create_index(
        "ix_summary_delivery_batches_dedup",
        "summary_delivery_batches",
        ["dedup_key", "state", "scheduled_at"],
        postgresql_where=sa.text("dedup_key IS NOT NULL"),
    )

    with op.batch_alter_table("summary_recipient_deliveries") as batch:
        batch.add_column(
            sa.Column(
                "suppressed_own_recording",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )

    op.create_index(
        "ix_meeting_share_invitations_address_pending",
        "meeting_share_invitations",
        ["normalized_address_hash", "status"],
        postgresql_where=sa.text("status IN ('pending', 'sending', 'sent')"),
    )

    op.create_index(
        "ix_meetings_started_at_active",
        "meetings",
        ["started_at", "ended_at"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    if _is_postgresql():
        # shared_with_me_lookup remains strictly FOR SELECT on viewer's own meetings/calendar
        op.execute(
            """
            create policy meetings_parallel_lookup_select
                on public.meetings
                for select
                using (
                    public.rec_context_kind() = 'shared_with_me_lookup'
                    and created_by_user_id = public.rec_current_user_id()
                )
            """
        )
        op.execute(
            """
            create policy calendar_context_links_parallel_lookup
                on public.recording_calendar_context_links
                for select
                using (
                    public.rec_context_kind() = 'shared_with_me_lookup'
                    and exists (
                        select 1
                        from public.meetings m
                        where m.id = recording_calendar_context_links.meeting_id
                          and m.workspace_id = recording_calendar_context_links.workspace_id
                          and m.created_by_user_id = public.rec_current_user_id()
                    )
                )
            """
        )
        op.execute(
            """
            create policy calendar_event_snapshots_parallel_lookup
                on public.calendar_event_snapshots
                for select
                using (
                    public.rec_context_kind() = 'shared_with_me_lookup'
                    and exists (
                        select 1
                        from public.recording_calendar_context_links rcl
                        join public.meetings m
                          on m.id = rcl.meeting_id
                         and m.workspace_id = rcl.workspace_id
                        where rcl.calendar_event_snapshot_id = calendar_event_snapshots.id
                          and rcl.workspace_id = calendar_event_snapshots.workspace_id
                          and m.created_by_user_id = public.rec_current_user_id()
                    )
                )
            """
        )
        op.execute(
            """
            create policy conference_link_candidates_parallel_lookup
                on public.conference_link_candidates
                for select
                using (
                    public.rec_context_kind() = 'shared_with_me_lookup'
                    and exists (
                        select 1
                        from public.recording_calendar_context_links rcl
                        join public.meetings m
                          on m.id = rcl.meeting_id
                         and m.workspace_id = rcl.workspace_id
                        where rcl.calendar_event_snapshot_id = conference_link_candidates.calendar_event_snapshot_id
                          and rcl.workspace_id = conference_link_candidates.workspace_id
                          and m.created_by_user_id = public.rec_current_user_id()
                    )
                )
            """
        )

        # Hardened SECURITY DEFINER helpers (explicit pg_temp last + schema-qualified tables)
        op.execute(
            """
            create or replace function public.rec_viral_trusted_caller()
            returns boolean
            language sql
            stable
            security definer
            set search_path = pg_catalog, public, pg_temp
            set row_security = off
            as $$
                select session_user in ('twobrain_rec_app', 'twobrain_rec_maintenance')
                    or exists (
                        select 1
                        from pg_catalog.pg_roles
                        where rolname = session_user
                          and rolsuper is true
                    )
            $$;
            """
        )
        op.execute(
            """
            create or replace function public.rec_resolve_verified_user_by_email(target_email text)
            returns uuid
            language sql
            stable
            security definer
            set search_path = pg_catalog, public, pg_temp
            set row_security = off
            as $$
                select ui.id
                from public.external_identities ei
                join public.user_identities ui on ui.id = ei.user_id
                where public.rec_viral_trusted_caller()
                  and target_email is not null
                  and ei.email is not null
                  and lower(btrim(ei.email)) = lower(btrim(target_email))
                  and ei.is_active is true
                  and ei.is_verified is true
                  and ui.status = 'active'
                  and ui.merged_into_user_id is null
                order by ei.last_seen_at desc nulls last, ei.created_at asc
                limit 1
            $$;
            """
        )
        op.execute(
            """
            create or replace function public.rec_workspace_verified_emails(
                target_workspace_id uuid,
                target_owner_user_id uuid
            )
            returns table(email text, is_owner boolean)
            language sql
            stable
            security definer
            set search_path = pg_catalog, public, pg_temp
            set row_security = off
            as $$
                select distinct
                    lower(btrim(ei.email)) as email,
                    (ei.user_id = target_owner_user_id) as is_owner
                from public.workspace_memberships wm
                join public.user_identities ui on ui.id = wm.user_id
                join public.external_identities ei on ei.user_id = ui.id
                where public.rec_viral_trusted_caller()
                  and (
                      (
                          public.rec_context_kind() in ('request', 'worker')
                          and public.rec_current_workspace_id() = target_workspace_id
                      )
                      or public.rec_maintenance_allowed()
                      or exists (
                          select 1 from pg_catalog.pg_roles where rolname = session_user and rolsuper is true
                      )
                  )
                  and wm.workspace_id = target_workspace_id
                  and wm.status = 'active'
                  and ui.status = 'active'
                  and ei.is_active is true
                  and ei.is_verified is true
                  and ei.email is not null
                  and btrim(ei.email) <> ''
            $$;
            """
        )
        op.execute(
            """
            create or replace function public.rec_resolve_user_display_names(target_user_ids uuid[])
            returns table(user_id uuid, display_name text)
            language sql
            stable
            security definer
            set search_path = pg_catalog, public, pg_temp
            set row_security = off
            as $$
                select ui.id as user_id, btrim(ui.display_name) as display_name
                from public.user_identities ui
                where public.rec_viral_trusted_caller()
                  and target_user_ids is not null
                  and ui.id = any(target_user_ids)
                  and ui.status = 'active'
                  and ui.display_name is not null
                  and btrim(ui.display_name) <> ''
            $$;
            """
        )
        op.execute(
            """
            create or replace function public.rec_count_pending_invitations_by_hashes(
                address_hashes text[],
                reference_now timestamptz default now()
            )
            returns integer
            language sql
            stable
            security definer
            set search_path = pg_catalog, public, pg_temp
            set row_security = off
            as $$
                select coalesce(count(*)::integer, 0)
                from public.meeting_share_invitations inv
                join public.meetings m
                  on m.id = inv.meeting_id
                 and m.workspace_id = inv.workspace_id
                where public.rec_viral_trusted_caller()
                  and address_hashes is not null
                  and inv.normalized_address_hash = any(address_hashes)
                  and inv.status in ('pending', 'sending', 'sent')
                  and coalesce(inv.read_expires_at, inv.expires_at) > coalesce(reference_now, now())
                  and m.deleted_at is null
                  and coalesce(m.deletion_state, 'none') = 'none'
            $$;
            """
        )
        op.execute(
            """
            create or replace function public.rec_claim_pending_invitations_for_user(
                target_user_id uuid,
                address_hashes text[],
                reference_now timestamptz default now()
            )
            returns integer
            language plpgsql
            security definer
            set search_path = pg_catalog, public, pg_temp
            set row_security = off
            as $$
            declare
                v_inv record;
                v_existing_grant_id uuid;
                v_claimed integer := 0;
                v_now timestamptz := coalesce(reference_now, now());
                v_meta json;
            begin
                if not public.rec_viral_trusted_caller() then
                    return 0;
                end if;
                if target_user_id is null or address_hashes is null then
                    return 0;
                end if;
                if not (
                    public.rec_current_user_id() = target_user_id
                    or public.rec_context_kind() in ('auth_public', 'auth_bootstrap', 'auth_callback_lookup')
                    or public.rec_maintenance_allowed()
                    or exists (
                        select 1 from pg_catalog.pg_roles where rolname = session_user and rolsuper is true
                    )
                ) then
                    return 0;
                end if;
                if not exists (
                    select 1
                    from public.user_identities ui
                    where ui.id = target_user_id
                      and ui.status = 'active'
                      and ui.merged_into_user_id is null
                ) then
                    return 0;
                end if;

                for v_inv in
                    select
                        inv.id,
                        inv.workspace_id,
                        inv.meeting_id,
                        inv.invited_by_user_id,
                        inv.normalized_address_hash,
                        inv.content_scope,
                        inv.published_summary_id,
                        inv.can_comment,
                        inv.can_edit,
                        inv.can_download,
                        inv.can_export,
                        coalesce(inv.read_expires_at, inv.expires_at) as grant_expires_at
                    from public.meeting_share_invitations inv
                    join public.meetings m
                      on m.id = inv.meeting_id
                     and m.workspace_id = inv.workspace_id
                    where inv.normalized_address_hash = any(address_hashes)
                      and inv.status in ('pending', 'sending', 'sent')
                      and coalesce(inv.read_expires_at, inv.expires_at) > v_now
                      and m.deleted_at is null
                      and coalesce(m.deletion_state, 'none') = 'none'
                    for update of inv skip locked
                loop
                    v_meta := json_build_object(
                        'source', 'accepted_external_invitation',
                        'recipient_address_hash', v_inv.normalized_address_hash
                    );
                    if v_inv.invited_by_user_id <> target_user_id then
                        select g.id
                        into v_existing_grant_id
                        from public.meeting_share_grants g
                        where g.workspace_id = v_inv.workspace_id
                          and g.meeting_id = v_inv.meeting_id
                          and g.audience_type = 'user'
                          and g.audience_id = target_user_id
                          and g.status = 'active'
                        for update
                        limit 1;

                        if v_existing_grant_id is null then
                            insert into public.meeting_share_grants (
                                id,
                                workspace_id,
                                meeting_id,
                                grant_type,
                                grantee_user_id,
                                audience_type,
                                audience_id,
                                content_scope,
                                published_summary_id,
                                publication_version,
                                can_comment,
                                can_edit,
                                can_download,
                                can_export,
                                created_by_user_id,
                                expires_at,
                                status,
                                metadata_json,
                                created_at
                            )
                            values (
                                gen_random_uuid(),
                                v_inv.workspace_id,
                                v_inv.meeting_id,
                                'user',
                                target_user_id,
                                'user',
                                target_user_id,
                                v_inv.content_scope,
                                v_inv.published_summary_id,
                                1,
                                v_inv.can_comment,
                                v_inv.can_edit,
                                v_inv.can_download,
                                v_inv.can_export,
                                v_inv.invited_by_user_id,
                                v_inv.grant_expires_at,
                                'active',
                                v_meta,
                                v_now
                            );
                        else
                            update public.meeting_share_grants
                            set hidden_by_recipient_at = null,
                                expires_at = case
                                    when expires_at is null then null
                                    when v_inv.grant_expires_at is null then null
                                    else greatest(expires_at, v_inv.grant_expires_at)
                                end,
                                published_summary_id = coalesce(v_inv.published_summary_id, published_summary_id),
                                content_scope = case
                                    when content_scope = 'full_meeting' or v_inv.content_scope = 'full_meeting'
                                        then 'full_meeting'
                                    else content_scope
                                end,
                                metadata_json = v_meta
                            where id = v_existing_grant_id;
                        end if;
                    end if;

                    update public.meeting_share_invitations
                    set status = 'accepted',
                        resolved_user_id = target_user_id,
                        accepted_at = v_now,
                        updated_at = v_now
                    where id = v_inv.id;

                    v_claimed := v_claimed + 1;
                end loop;

                return v_claimed;
            end;
            $$;
            """
        )
        op.execute(
            """
            create or replace function public.rec_hide_shared_grant_for_recipient(
                target_workspace_id uuid,
                target_grant_id uuid,
                target_user_id uuid,
                reference_now timestamptz default now()
            )
            returns boolean
            language plpgsql
            security definer
            set search_path = pg_catalog, public, pg_temp
            set row_security = off
            as $$
            declare
                v_now timestamptz := coalesce(reference_now, now());
                v_updated integer := 0;
            begin
                if not public.rec_viral_trusted_caller() then
                    return false;
                end if;
                if target_user_id is null or target_grant_id is null or target_workspace_id is null then
                    return false;
                end if;
                if not (
                    public.rec_current_user_id() = target_user_id
                    or exists (
                        select 1 from pg_catalog.pg_roles where rolname = session_user and rolsuper is true
                    )
                ) then
                    return false;
                end if;

                update public.meeting_share_grants
                set hidden_by_recipient_at = coalesce(hidden_by_recipient_at, v_now)
                where id = target_grant_id
                  and workspace_id = target_workspace_id
                  and audience_type = 'user'
                  and grantee_user_id = target_user_id
                  and status = 'active'
                  and (expires_at is null or expires_at > v_now);

                get diagnostics v_updated = row_count;
                return v_updated > 0;
            end;
            $$;
            """
        )
        op.execute(
            """
            create or replace function public.rec_coordinate_autosend_dedup(
                target_workspace_id uuid,
                target_batch_id uuid
            )
            returns boolean
            language plpgsql
            security definer
            set search_path = pg_catalog, public, pg_temp
            set row_security = off
            as $$
            declare
                v_batch record;
                v_own_dur integer := 0;
                v_own_org integer := 1;
                v_winner record;
                v_winner_name text;
            begin
                if not public.rec_viral_trusted_caller() then
                    return false;
                end if;

                select b.id, b.workspace_id, b.meeting_id, b.owner_user_id, b.automatic,
                       b.dedup_key, b.state, b.auto_authority_json, b.created_at
                into v_batch
                from public.summary_delivery_batches b
                where b.id = target_batch_id
                  and b.workspace_id = target_workspace_id;

                if not found
                   or not v_batch.automatic
                   or v_batch.dedup_key is null
                   or v_batch.state in ('cancelled', 'requires_review', 'completed') then
                    return false;
                end if;

                perform pg_advisory_xact_lock(hashtextextended(v_batch.dedup_key, 0));

                select b.id, b.workspace_id, b.meeting_id, b.owner_user_id, b.automatic,
                       b.dedup_key, b.state, b.auto_authority_json, b.created_at
                into v_batch
                from public.summary_delivery_batches b
                where b.id = target_batch_id
                  and b.workspace_id = target_workspace_id
                for update;

                if not found
                   or not v_batch.automatic
                   or v_batch.dedup_key is null
                   or v_batch.state in ('cancelled', 'requires_review', 'completed') then
                    return false;
                end if;

                select coalesce(m.duration_seconds, 0)
                into v_own_dur
                from public.meetings m
                where m.id = v_batch.meeting_id;
                v_own_dur := coalesce(v_own_dur, 0);

                if coalesce((v_batch.auto_authority_json ->> 'is_organizer')::boolean, false) then
                    v_own_org := 0;
                else
                    v_own_org := 1;
                end if;

                select
                    p.id,
                    p.owner_user_id,
                    p.state,
                    (case when coalesce((p.auto_authority_json ->> 'is_organizer')::boolean, false) then 0 else 1 end) as org_rank,
                    -coalesce(pm.duration_seconds, 0) as neg_dur,
                    p.created_at
                into v_winner
                from public.summary_delivery_batches p
                left join public.meetings pm on pm.id = p.meeting_id
                where p.dedup_key = v_batch.dedup_key
                  and p.automatic is true
                  and p.id <> v_batch.id
                  and p.state in ('pending', 'sending', 'completed')
                  and p.suppressed_by_batch_id is null
                order by
                    (case when p.state in ('sending', 'completed') then 0 else 1 end) asc,
                    (case when coalesce((p.auto_authority_json ->> 'is_organizer')::boolean, false) then 0 else 1 end) asc,
                    -coalesce(pm.duration_seconds, 0) asc,
                    p.created_at asc,
                    p.id::text asc
                limit 1;

                if not found then
                    return false;
                end if;

                if v_winner.state not in ('sending', 'completed') then
                    if (v_winner.org_rank, v_winner.neg_dur, v_winner.created_at, v_winner.id::text)
                       >= (v_own_org, -v_own_dur, v_batch.created_at, v_batch.id::text) then
                        return false;
                    end if;
                end if;

                select coalesce(nullif(btrim(ui.display_name), ''), 'коллега')
                into v_winner_name
                from public.user_identities ui
                where ui.id = v_winner.owner_user_id;
                v_winner_name := coalesce(v_winner_name, 'коллега');

                update public.summary_delivery_batches
                set state = 'cancelled',
                    failure_code = 'deduplicated_by_colleague',
                    cancelled_at = now(),
                    suppressed_by_batch_id = v_winner.id,
                    suppressed_by_sender_name = left(v_winner_name, 160)
                where id = v_batch.id
                  and workspace_id = target_workspace_id;

                update public.summary_recipient_deliveries
                set state = 'cancelled',
                    failure_code = 'deduplicated_by_colleague'
                where batch_id = v_batch.id
                  and workspace_id = target_workspace_id
                  and state = 'pending';

                return true;
            end;
            $$;
            """
        )
        op.execute(
            """
            create or replace function public.rec_find_shared_parallel_grants(
                target_viewer_user_id uuid,
                target_meeting_id uuid,
                target_started_at timestamptz,
                target_ended_at timestamptz,
                target_ical_uid text,
                target_conf_hashes text[]
            )
            returns table(
                grant_id uuid,
                shared_workspace_id uuid,
                shared_meeting_id uuid,
                content_scope text,
                duration_seconds integer,
                sender_name text,
                match_reason text
            )
            language sql
            stable
            security definer
            set search_path = pg_catalog, public, pg_temp
            set row_security = off
            as $$
                with candidate_grants as (
                    select
                        g.id as grant_id,
                        g.workspace_id as shared_workspace_id,
                        g.meeting_id as shared_meeting_id,
                        g.content_scope::text as content_scope,
                        coalesce(m.duration_seconds, 0) as duration_seconds,
                        m.started_at as m_start,
                        coalesce(
                            m.ended_at,
                            m.started_at + make_interval(secs => greatest(0, coalesce(m.duration_seconds, 0)))
                        ) as m_end,
                        coalesce(nullif(btrim(ui.display_name), ''), 'Коллега') as sender_name,
                        lower(btrim(coalesce(ces.ical_uid, ''))) as m_ical_uid,
                        ces.id as event_id,
                        coalesce(
                            (
                                select array_agg(clc.url_hash::text)
                                from public.conference_link_candidates clc
                                where ces.id is not null
                                  and clc.calendar_event_snapshot_id = ces.id
                                  and clc.workspace_id = g.workspace_id
                                  and clc.url_hash is not null
                            ),
                            array[]::text[]
                        ) as m_conf_hashes
                    from public.meeting_share_grants g
                    join public.meetings m
                      on m.id = g.meeting_id
                     and m.workspace_id = g.workspace_id
                    left join public.user_identities ui
                      on ui.id = g.created_by_user_id
                    left join lateral (
                        select rcl.calendar_event_snapshot_id
                        from public.recording_calendar_context_links rcl
                        where rcl.workspace_id = m.workspace_id
                          and rcl.meeting_id = m.id
                          and rcl.context_state in ('matched_auto', 'matched_user', 'legacy_linked')
                        limit 1
                    ) link_ctx on true
                    left join public.calendar_event_snapshots ces
                      on ces.id = link_ctx.calendar_event_snapshot_id
                    where public.rec_viral_trusted_caller()
                      and (
                          public.rec_current_user_id() = target_viewer_user_id
                          or exists (
                              select 1 from pg_catalog.pg_roles where rolname = session_user and rolsuper is true
                          )
                      )
                      and g.audience_type = 'user'
                      and g.grantee_user_id = target_viewer_user_id
                      and g.status = 'active'
                      and g.hidden_by_recipient_at is null
                      and (g.expires_at is null or g.expires_at > now())
                      and m.id <> target_meeting_id
                      and m.deleted_at is null
                      and coalesce(m.deletion_state, 'none') = 'none'
                      and m.started_at is not null
                      and target_started_at is not null
                      and m.started_at between (target_started_at - interval '90 minutes')
                                           and (target_started_at + interval '90 minutes')
                )
                select
                    cg.grant_id,
                    cg.shared_workspace_id,
                    cg.shared_meeting_id,
                    cg.content_scope,
                    cg.duration_seconds,
                    cg.sender_name,
                    case
                        when target_ical_uid is not null
                             and btrim(target_ical_uid) <> ''
                             and cg.m_ical_uid = lower(btrim(target_ical_uid))
                            then 'ical_uid'
                        when target_conf_hashes is not null
                             and cardinality(target_conf_hashes) > 0
                             and cg.m_conf_hashes && target_conf_hashes
                             and abs(extract(epoch from (target_started_at - cg.m_start))) <= 1500
                             and least(target_ended_at, cg.m_end) > greatest(target_started_at, cg.m_start)
                            then 'conference_link'
                        else 'time_overlap'
                    end as match_reason
                from candidate_grants cg
                where
                    (
                        target_ical_uid is not null
                        and btrim(target_ical_uid) <> ''
                        and cg.m_ical_uid = lower(btrim(target_ical_uid))
                    )
                    or (
                        target_conf_hashes is not null
                        and cardinality(target_conf_hashes) > 0
                        and cg.m_conf_hashes && target_conf_hashes
                        and abs(extract(epoch from (target_started_at - cg.m_start))) <= 1500
                        and least(target_ended_at, cg.m_end) > greatest(target_started_at, cg.m_start)
                    )
                    or (
                        -- Only fall back to time overlap if neither ical_uid nor conference links conflict!
                        not (
                            target_ical_uid is not null
                            and btrim(target_ical_uid) <> ''
                            and cg.m_ical_uid <> ''
                            and cg.m_ical_uid <> lower(btrim(target_ical_uid))
                        )
                        and not (
                            target_conf_hashes is not null
                            and cardinality(target_conf_hashes) > 0
                            and cardinality(cg.m_conf_hashes) > 0
                            and not (cg.m_conf_hashes && target_conf_hashes)
                        )
                        and target_ended_at > target_started_at
                        and cg.m_end > cg.m_start
                        and abs(extract(epoch from (target_started_at - cg.m_start))) <= 1500
                        and least(target_ended_at, cg.m_end) > greatest(target_started_at, cg.m_start)
                        and (
                            extract(epoch from (least(target_ended_at, cg.m_end) - greatest(target_started_at, cg.m_start)))
                            / least(
                                extract(epoch from (target_ended_at - target_started_at)),
                                extract(epoch from (cg.m_end - cg.m_start))
                            )
                        ) >= 0.5
                    )
                order by cg.duration_seconds desc, cg.grant_id
                limit 5
            $$;
            """
        )

        # Note: roles (twobrain_rec_app / twobrain_rec_maintenance) may be created AFTER
        # alembic upgrade head in fresh DB bootstrap / test harnesses (see 0073_account_auth_linking.py:105),
        # so EXECUTE stays granted to PUBLIC while rec_viral_trusted_caller() strictly enforces
        # session_user in ('twobrain_rec_app', 'twobrain_rec_maintenance') inside every function body.
        for fn_sig in _PG_FUNCTIONS:
            op.execute(f"grant execute on function public.{fn_sig} to public")
            op.execute(
                f"""
                do $$
                begin
                    if exists (select 1 from pg_catalog.pg_roles where rolname = 'twobrain_rec_app') then
                        grant execute on function public.{fn_sig} to twobrain_rec_app;
                    end if;
                    if exists (select 1 from pg_catalog.pg_roles where rolname = 'twobrain_rec_maintenance') then
                        grant execute on function public.{fn_sig} to twobrain_rec_maintenance;
                    end if;
                end
                $$;
                """
            )


def downgrade() -> None:
    if _is_postgresql():
        for fn_sig in reversed(_PG_FUNCTIONS):
            op.execute(f"drop function if exists public.{fn_sig}")
        for table, policy in (
            ("conference_link_candidates", "conference_link_candidates_parallel_lookup"),
            ("calendar_event_snapshots", "calendar_event_snapshots_parallel_lookup"),
            ("recording_calendar_context_links", "calendar_context_links_parallel_lookup"),
            ("meetings", "meetings_parallel_lookup_select"),
        ):
            op.execute(f"drop policy if exists {policy} on public.{table}")
    op.drop_index("ix_meetings_started_at_active", table_name="meetings")
    op.drop_index(
        "ix_meeting_share_invitations_address_pending",
        table_name="meeting_share_invitations",
    )
    with op.batch_alter_table("summary_recipient_deliveries") as batch:
        batch.drop_column("suppressed_own_recording")
    op.drop_index("ix_summary_delivery_batches_dedup", table_name="summary_delivery_batches")
    with op.batch_alter_table("summary_delivery_batches") as batch:
        batch.drop_column("suppressed_by_sender_name")
        batch.drop_column("suppressed_by_batch_id")
        batch.drop_column("dedup_key")
    with op.batch_alter_table("meeting_share_grants") as batch:
        batch.drop_column("hidden_by_recipient_at")
    with op.batch_alter_table("summary_sharing_preferences") as batch:
        batch.drop_column("viral_copy_footer_enabled")
        batch.drop_column("auto_share_enabled_at")
        batch.drop_column("auto_share_mode")
