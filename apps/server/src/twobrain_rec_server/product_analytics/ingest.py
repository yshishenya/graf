from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Callable, Mapping
from contextlib import ExitStack, asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.auth.context import AuthenticatedPrincipal
from twobrain_rec_server.auth.sessions import is_session_token_valid, session_device_access
from twobrain_rec_server.cabinet.result_projection_session import (
    ResultAdmissionSession,
    ResultInspectionSession,
    default_result_deadlines,
    result_admission_session,
    result_inspection_session,
    validate_result_deadlines,
)
from twobrain_rec_server.config import Settings
from twobrain_rec_server.db.models import (
    AuthSession,
    AuthSessionDeviceBinding,
    RegisteredDevice,
    UserIdentity,
    Workspace,
    WorkspaceMembership,
)
from twobrain_rec_server.db.tenant_context import (
    TenantDatabaseContext,
    WorkspaceAuthContext,
    apply_tenant_context,
)
from twobrain_rec_server.product_analytics.activation_fence import ActivationFence, activation_fence
from twobrain_rec_server.product_analytics.delivery_gap import AnalyticsDeliveryGap
from twobrain_rec_server.product_analytics.event_catalog import (
    yandex_offline_conversion_event_names,
)
from twobrain_rec_server.product_analytics.events import (
    ProductActivationEvent,
    build_activation_event,
)
from twobrain_rec_server.product_analytics.identity import build_safe_identity
from twobrain_rec_server.product_analytics.legal_basis_gate import (
    activation_milestone_write_blockers,
)
from twobrain_rec_server.product_analytics.milestones import (
    MILESTONE_STATUS_DUPLICATE,
    admit_account_milestone,
)
from twobrain_rec_server.product_analytics.posthog_client import ProviderDeliveryResult
from twobrain_rec_server.product_analytics.provider_delivery_gate import (
    resolve_provider_delivery_gate,
)
from twobrain_rec_server.product_analytics.telemetry_gate import analytics_collection_allowed
from twobrain_rec_server.product_analytics.yandex_offline import YandexOfflineConversionExporter

if TYPE_CHECKING:
    from twobrain_rec_server.cabinet.result_visibility import ResultViewBinding

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _AccountAdmissionContext:
    db: AsyncSession
    started_at: datetime | None = None
    recheck: Callable[[], None] | None = None
    owner: ResultInspectionSession | None = None
    # Database clock read from the same snapshot; set only by the real period context.
    # When present, the account must have been created inside the local period.
    db_now: datetime | None = None


@lru_cache(maxsize=1)
def _packaged_schema_head() -> str | None:
    # Reading every migration file is slow; the packaged head cannot change at runtime.
    return ScriptDirectory(str(
        Path(__file__).resolve().parents[1] / "db" / "migrations"
    )).get_current_head()


@dataclass(frozen=True, slots=True)
class _ActivationBinding:
    """Server-owned expectations for one admission; never taken from a request."""

    fence: ActivationFence
    source_sha: str
    image_id: str
    schema_head: str


def _open_activation_binding(stack: ExitStack) -> _ActivationBinding:
    """Server-owned expectations plus the shared fence; held until the stack exits.

    Any missing or malformed part refuses admission. Nothing here comes from a request.
    """
    source_sha = os.environ["GRAF_DEV_SOURCE_SHA"]
    image_id = os.environ["GRAF_PRODUCT_ACTIVATION_IMAGE_ID"]
    if (re.fullmatch(r"[0-9a-f]{40}", source_sha) is None
            or re.fullmatch(r"sha256:[0-9a-f]{64}", image_id) is None):
        raise PermissionError("activation binding unavailable")
    schema_head = _packaged_schema_head()
    if schema_head is None:
        raise PermissionError("activation binding unavailable")
    fence = stack.enter_context(activation_fence(
        Path(os.environ["GRAF_PRODUCT_ACTIVATION_STATE_FILE"]),
        owner_uid=int(os.environ["GRAF_PRODUCT_ACTIVATION_OWNER_UID"]),
    ))
    return _ActivationBinding(fence, source_sha, image_id, schema_head)


@asynccontextmanager
async def _account_session(sessionmaker):
    async with sessionmaker() as db:
        yield _AccountAdmissionContext(db)


@dataclass(frozen=True, slots=True)
class ProductAnalyticsIngestResult:
    accepted: bool
    status: str
    event: ProductActivationEvent | None
    provider_results: list[ProviderDeliveryResult]
    delivery_gap: AnalyticsDeliveryGap | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "status": self.status,
            "event": self.event.as_payload() if self.event else None,
            "provider_results": [result.as_dict() for result in self.provider_results],
            "delivery_gap": self.delivery_gap.as_dict() if self.delivery_gap else None,
        }


class ProductAnalyticsIngestService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def ingest(
        self,
        payload: Mapping[str, Any],
        *,
        telemetry_gate_state: str = "accepted",
    ) -> ProductAnalyticsIngestResult:
        """Validate only. Legacy callers cannot count or deliver without a DB/account."""
        if not self.settings.product_analytics_enabled:
            return ProductAnalyticsIngestResult(False, "disabled", None, [])
        if not analytics_collection_allowed(telemetry_gate_state):
            return ProductAnalyticsIngestResult(False, "telemetry_gate_required", None, [])
        event = build_activation_event(
            str(payload.get("event_name", "")),
            stable_pseudonymous_user_id=payload.get("stable_pseudonymous_user_id"),
            occurred_at=_parse_occurred_at(payload.get("occurred_at")),
            properties=payload.get("properties") if isinstance(payload.get("properties"), Mapping) else {},
        )
        return ProductAnalyticsIngestResult(False, "trusted_context_required", event, [])

    async def ingest_authenticated(
        self,
        payload: Mapping[str, Any],
        *,
        principal: AuthenticatedPrincipal | None,
        sessionmaker,
        source_kind: str,
        telemetry_gate_state: str = "accepted",
    ) -> ProductAnalyticsIngestResult:
        """Common HTTP/server-auth admission. Own the transaction; never send here."""
        validated = self.ingest(payload, telemetry_gate_state=telemetry_gate_state)
        event = validated.event
        if event is None:
            return validated

        def refused(status: str) -> ProductAnalyticsIngestResult:
            return ProductAnalyticsIngestResult(False, status, None, [])

        if event.event_name == "desktop_first_opened":
            # No existing trusted install key. A client-chosen ID is not one.
            return refused("install_key_unverified")
        if principal is None:
            return refused("authentication_required")
        identity = build_safe_identity(user_source_id=str(principal.user_id)).stable_pseudonymous_user_id
        if event.stable_pseudonymous_user_id != identity or event.properties.get(
            "stable_pseudonymous_user_id", identity
        ) != identity:
            return refused("identity_mismatch")
        if source_kind not in {"desktop", "server"}:
            return refused("trigger_unverified")
        if event.event_name == "desktop_account_connected" and source_kind != "server":
            return refused("trigger_unverified")
        if event.event_name in {"first_result_viewed", "first_value_session_completed"}:
            # T112 will provide an owner/ready/visible-result server trigger.
            return refused("trigger_unverified")
        workspace_id = principal.session_workspace_id
        if workspace_id is None and len(principal.workspace_ids) == 1:
            workspace_id = next(iter(principal.workspace_ids))
        if workspace_id is None or workspace_id not in principal.workspace_ids:
            return refused("authentication_required")
        if sessionmaker is None:
            return refused("database_unavailable")
        validation_mode = self.settings.product_analytics_validation_mode
        if activation_milestone_write_blockers(self.settings):
            return refused("admission_blocked")
        binding: _ActivationBinding | None = None

        async def save_decision():
            async with self._account_transaction(principal, workspace_id, sessionmaker) as context:
                row, created = await self._admit_event(
                    context, event, account_id=principal.user_id, source_kind=source_kind,
                    validation_mode=validation_mode, binding=binding,
                )
                saved_event = build_activation_event(
                    row.event_name,
                    stable_pseudonymous_user_id=identity,
                    occurred_at=row.occurred_at,
                    properties=row.safe_payload["properties"],
                )
            return saved_event, created

        try:
            with ExitStack() as stack:
                try:
                    binding = _open_activation_binding(stack)
                except (KeyError, ValueError, OSError, CommandError):  # PermissionError is an OSError
                    return refused("admission_blocked")
                # AsyncSession.__aexit__ shields a separate close task. Keep one
                # uncancelled owner of the entire session, including that close,
                # so repeated request cancellation cannot release SH early.
                operation = asyncio.create_task(save_decision())
                cancelled = None
                while True:
                    try:
                        await asyncio.shield(operation)
                        break
                    except asyncio.CancelledError as exc:
                        if cancelled is None:
                            cancelled = exc
                        if operation.done():
                            break
                    except Exception:
                        break  # Extract the owner's exception below, even after cancellation.
                try:
                    saved_event, created = operation.result()
                finally:
                    if cancelled is not None:
                        raise cancelled
        except PermissionError:
            return refused("admission_blocked")
        except Exception:  # analytics failure must not undo sign-in or a recording
            return refused("database_unavailable")
        return ProductAnalyticsIngestResult(
            True, "accepted" if created else MILESTONE_STATUS_DUPLICATE, saved_event, []
        )

    @asynccontextmanager
    async def _result_period_context(self, sessionmaker, *, work_deadline, cleanup_deadline, inspection=False):
        """Own the operator fence and the DB snapshot for one result pair.

        The shared fence is opened first and released last, after the owned session
        has closed. started_at comes only from the operator's ready receipt, which
        is compared with the cluster, database and schema read from this very
        snapshot. No date, setting or request can supply it. Any missing or stale
        part refuses, so while the operator has not accepted a restore this stays
        closed. Tests may still substitute the whole context.
        """
        validation_mode = self.settings.product_analytics_validation_mode
        if activation_milestone_write_blockers(self.settings):
            # The closed gate must not cost a fence, a pooled connection or a snapshot.
            raise PermissionError("milestone admission blocked")
        with ExitStack() as stack:
            binding = _open_activation_binding(stack)
            factory = result_inspection_session if inspection else result_admission_session
            async with factory(
                sessionmaker, work_deadline=work_deadline, cleanup_deadline=cleanup_deadline,
            ) as owner:
                actual = await owner.read_runtime_binding()
                if (actual["db_name"] != make_url(self.settings.database_url).database
                        or actual["schema_revision"] != binding.schema_head):
                    raise PermissionError("activation_database_binding_unverified")
                expected = {
                    "source_sha": binding.source_sha, "image_id": binding.image_id,
                    **{key: actual[key] for key in ("cluster_id", "db_name", "db_oid", "schema_revision")},
                }

                def read_ready() -> dict:
                    ready = binding.fence.read_ready(expected=expected)
                    if (ready["mode"] != validation_mode
                            or self.settings.product_analytics_validation_mode != validation_mode):
                        raise PermissionError("activation_mode_mismatch")
                    return ready

                started_at = datetime.fromisoformat(read_ready()["started_at"])

                def recheck() -> None:
                    # The period start used for the account check must not move.
                    if datetime.fromisoformat(read_ready()["started_at"]) != started_at:
                        raise PermissionError("activation_period_changed")

                yield _AccountAdmissionContext(
                    owner.db, started_at=started_at, recheck=recheck, owner=owner,
                    db_now=actual["db_now"],
                )

    def _check_admission(self, context: _AccountAdmissionContext) -> None:
        try:
            if context.owner is not None:
                context.owner.checkpoint()
            if activation_milestone_write_blockers(self.settings):
                raise PermissionError("milestone admission blocked")
            if context.recheck is not None:
                context.recheck()
            if context.owner is not None:
                context.owner.checkpoint()
        except BaseException:
            if context.owner is not None:
                context.owner.failed = context.owner.budget.failed = True
            raise

    @asynccontextmanager
    async def _account_transaction(
        self, principal, workspace_id, sessionmaker, *, require_period=False,
        work_deadline=None, cleanup_deadline=None, source_kind=None, inspection=False,
    ):
        if inspection and not require_period:
            raise PermissionError("inspection period required")
        source = (self._result_period_context(
            sessionmaker, work_deadline=work_deadline, cleanup_deadline=cleanup_deadline,
            **({"inspection": True} if inspection else {}),
        ) if require_period else _account_session(sessionmaker))
        async with source as context:
            if context is None or (require_period and (
                not isinstance(context, _AccountAdmissionContext)
                or type(context.owner) is not (ResultInspectionSession if inspection else ResultAdmissionSession)
                or context.db is not context.owner.db
                or context.owner.deadline != work_deadline
                or not isinstance(context.started_at, datetime) or context.started_at.utcoffset() is None
                or context.started_at > datetime.now(UTC) or context.recheck is None
            )):
                raise PermissionError("milestone period unverified")
            async with asyncio.timeout_at(work_deadline if require_period else None):
                self._check_admission(context)
                db = context.db
                auth_context = WorkspaceAuthContext(
                    organization_id=principal.organization_id, workspace_id=workspace_id,
                    user_id=principal.user_id, context_kind="auth_bootstrap",
                )
                if require_period:
                    context.owner.bind_account(principal.user_id, source_kind)
                    await context.owner.tenant(auth_context)
                else:
                    await apply_tenant_context(db, auth_context)
                if require_period:
                    account = (await db.execute(select(UserIdentity.id, UserIdentity.created_at).where(
                        UserIdentity.id == principal.user_id, UserIdentity.status == "active",
                        UserIdentity.organization_id == principal.organization_id,
                        UserIdentity.merged_into_user_id.is_(None),
                    ).with_for_update(read=True))).one_or_none()
                    if account is None:
                        raise PermissionError("milestone account unavailable")
                    if context.db_now is not None:
                        # The same fixed T0 as the other ingress: an account that existed
                        # at or before the start of the local period never gets a milestone.
                        created = account.created_at
                        if (created is None or created.tzinfo is None
                                or not context.started_at < created <= context.db_now):
                            raise PermissionError("activation_account_outside_t0")
                if require_period:
                    session = await self._lock_result_session(db, principal, workspace_id, owner=context.owner)
                    period_recheck = context.recheck

                    def recheck():
                        period_recheck()
                        if not is_session_token_valid(session, datetime.now(UTC)):
                            raise PermissionError("result session expired")

                    context = replace(context, recheck=recheck)
                yield context
                if require_period and inspection:
                    self._check_admission(context)
                elif require_period:
                    await context.owner.commit_pair(lambda: self._check_admission(context))
                else:
                    self._check_admission(context)
                    await db.commit()

    async def _lock_result_session(self, db, principal, workspace_id, *, owner):
        if (
            not principal.auth_via_session or principal.session_id is None
            or principal.session_workspace_id != workspace_id
            or workspace_id not in principal.workspace_ids
            or self.settings.web_login_workspace_id is None
            or workspace_id == self.settings.web_login_workspace_id
        ):
            raise PermissionError("result session unavailable")
        session = await db.scalar(select(AuthSession).where(
            AuthSession.id == principal.session_id,
            AuthSession.user_id == principal.user_id,
            AuthSession.workspace_id == workspace_id,
        ).with_for_update().execution_options(populate_existing=True))
        if session is None or not is_session_token_valid(session, datetime.now(UTC)):
            raise PermissionError("result session unavailable")
        membership = await db.scalar(select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == principal.user_id,
        ).with_for_update(read=True).execution_options(populate_existing=True))
        workspace = await db.scalar(select(Workspace).where(
            Workspace.id == workspace_id,
        ).with_for_update(read=True).execution_options(populate_existing=True))
        if (
            membership is None or membership.status != "active" or workspace is None
            or workspace.organization_id != principal.organization_id
            or (workspace.kind == "personal" and (
                workspace.owner_user_id != principal.user_id or membership.role != "owner"
            ))
        ):
            raise PermissionError("result workspace unavailable")
        await owner.tenant(TenantDatabaseContext(
            organization_id=principal.organization_id, workspace_id=workspace_id,
            user_id=principal.user_id, auth_session_id=session.id,
            device_id=principal.session_device_id,
        ))
        # The parent UPDATE lock also excludes new binding rows via their FK.
        links = list(await db.scalars(select(AuthSessionDeviceBinding).where(
            AuthSessionDeviceBinding.auth_session_id == session.id,
        ).order_by(AuthSessionDeviceBinding.id).with_for_update(read=True)
            .execution_options(populate_existing=True)))
        device_ids = {link.registered_device_id for link in links}
        if session.device_id is not None:
            device_ids.add(session.device_id)
        devices = list(await db.scalars(select(RegisteredDevice).where(
            RegisteredDevice.id.in_(device_ids),
        ).order_by(RegisteredDevice.id).with_for_update(read=True)
            .execution_options(populate_existing=True))) if device_ids else []
        allowed, device = session_device_access(session, {row.id: row for row in devices}, links)
        if not allowed or (device.id if device is not None else None) != principal.session_device_id:
            raise PermissionError("result device unavailable")
        return session

    async def _admit_event(
        self, context, event, *, account_id, source_kind, validation_mode: str | None = None,
        binding: _ActivationBinding | None = None,
    ):
        # The mode seen before any lock wait must still hold right before INSERT.
        validation_mode = validation_mode or self.settings.product_analytics_validation_mode

        def before_insert():
            self._check_admission(context)
            if self.settings.product_analytics_validation_mode != validation_mode:
                raise PermissionError("milestone admission blocked")
            if validation_mode == "local_only":
                # Local period: the decision is kept, no recipient intent is created.
                if not self.settings.product_analytics_local_only_configuration_valid():
                    raise PermissionError("local_only configuration changed")
                return ()
            return tuple(
                provider for provider in ("posthog", "yandex")
                if (provider != "yandex" or (
                    event.event_name in yandex_offline_conversion_event_names()
                    and YandexOfflineConversionExporter.from_settings(self.settings).transfer_decision(event).allowed
                ))
                and resolve_provider_delivery_gate(self.settings, provider=provider).allowed
            )

        if context.owner is not None:
            return await context.owner.admit_event(
                event, account_id=account_id, source_kind=source_kind, before_insert=before_insert,
            )
        if binding is None:
            raise PermissionError("activation binding unavailable")

        async def bound_before_insert() -> tuple[str, ...]:
            # Read the actual cluster, database, schema and account from the held
            # transaction, never from the operator receipt that is compared to them.
            rows = (await context.db.execute(text("""
                SELECT pg_catalog.current_database() AS db_name, d.oid::bigint AS db_oid,
                       c.system_identifier::text AS cluster_id, a.version_num AS schema_revision,
                       u.created_at AS account_created_at, pg_catalog.clock_timestamp() AS db_now
                FROM pg_catalog.pg_database AS d
                CROSS JOIN pg_catalog.pg_control_system() AS c
                CROSS JOIN public.alembic_version AS a
                JOIN public.user_identities AS u ON u.id = :account_id
                WHERE d.datname = pg_catalog.current_database()
            """), {"account_id": account_id})).mappings().all()
            if (len(rows) != 1 or rows[0]["db_name"] != make_url(self.settings.database_url).database
                    or rows[0]["schema_revision"] != binding.schema_head):
                raise PermissionError("activation_database_binding_unverified")
            actual = rows[0]
            # No await after this point: the SELECT may have waited while the
            # operator revoked the basis or readiness, so everything is fresh now.
            providers = before_insert()
            ready = binding.fence.read_ready(expected={
                "source_sha": binding.source_sha, "image_id": binding.image_id,
                **{key: actual[key] for key in ("cluster_id", "db_name", "db_oid", "schema_revision")},
            })
            if ready.get("mode", validation_mode) != validation_mode:
                # A local_only receipt must never admit another runtime mode.
                raise PermissionError("activation_mode_mismatch")
            if validation_mode == "local_only":
                created = actual["account_created_at"]
                if (created is None or created.tzinfo is None
                        or not datetime.fromisoformat(ready["started_at"]) < created <= actual["db_now"]):
                    raise PermissionError("activation_account_outside_t0")
            return providers

        return await admit_account_milestone(
            context.db, event, account_id=account_id,
            source_kind=source_kind, before_insert=bound_before_insert,
        )

    async def admit_result_view(
        self, *, principal: AuthenticatedPrincipal | None, workspace_id: UUID,
        sessionmaker,
        verify_view: Callable[[AsyncSession, datetime], Awaitable[ResultViewBinding | None]],
        surface: str,
        work_deadline: float | None = None, cleanup_deadline: float | None = None,
    ) -> bool:
        """Internal pair admission; the verifier must lock/recheck auth/source/proof.

        No HTTP/event payload supplies this callback or the protected period.
        A binding alone is not a fresh access decision.
        """
        if (
            principal is None or not principal.auth_via_session or principal.session_id is None
            or workspace_id not in principal.workspace_ids
            or principal.session_workspace_id != workspace_id or sessionmaker is None
            or surface not in {"cabinet_web", "cabinet_desktop"}
        ):
            return False
        try:
            if work_deadline is None and cleanup_deadline is None:
                work_deadline, cleanup_deadline = default_result_deadlines(
                    asyncio.get_running_loop().time()
                )
            validate_result_deadlines(work_deadline, cleanup_deadline)
            async with asyncio.timeout_at(cleanup_deadline):
                async with self._account_transaction(
                    principal, workspace_id, sessionmaker, require_period=True,
                    work_deadline=work_deadline, cleanup_deadline=cleanup_deadline,
                    source_kind="browser" if surface == "cabinet_web" else "desktop",
                ) as context:
                    binding = await verify_view(context.db, context.started_at)
                    context.owner.checkpoint()
                    if (
                        binding is None or binding.source.owner_id != principal.user_id
                        or binding.source.workspace_id != workspace_id
                        or binding.auth_session_id != principal.session_id
                        or binding.session_device_id != principal.session_device_id
                    ):
                        raise PermissionError("result view unavailable")
                    # Reuse the catalog builders without creating an import cycle with web routes.
                    from twobrain_rec_server.cabinet.web import (
                        build_first_result_viewed_product_analytics_payload,
                        build_first_value_product_analytics_payload,
                    )

                    identity = build_safe_identity(user_source_id=str(principal.user_id)).stable_pseudonymous_user_id
                    payloads = (
                        build_first_result_viewed_product_analytics_payload(
                            stable_pseudonymous_user_id=identity, result_state="ready",
                            useful_output_present=True, surface=surface,
                        ),
                        build_first_value_product_analytics_payload(
                            stable_pseudonymous_user_id=identity, result_state="ready",
                            useful_output_present=True, useful_result_type=binding.block_type,
                            first_recording_completed=binding.source.first_recording_completed,
                        ),
                    )
                    for payload in payloads:
                        if payload is None or (event := self.ingest(payload).event) is None:
                            raise PermissionError("result event unavailable")
                        await self._admit_event(
                            context, event, account_id=principal.user_id,
                            source_kind="browser" if surface == "cabinet_web" else "desktop",
                        )
            return True
        except Exception as error:
            # The caller only needs a refusal; the operator needs the reason class
            # (for example a spent time budget). Never log the message or any data.
            logger.info("result_view_admission_refused reason=%s", type(error).__name__)
            return False

    async def _inspect_result_view(
        self, *, principal, workspace_id, sessionmaker, inspect_view, surface,
        work_deadline, cleanup_deadline,
    ):
        if (
            principal is None or not principal.auth_via_session or principal.session_id is None
            or workspace_id not in principal.workspace_ids
            or principal.session_workspace_id != workspace_id or sessionmaker is None
            or surface not in {"cabinet_web", "cabinet_desktop"}
        ):
            return None
        try:
            validate_result_deadlines(work_deadline, cleanup_deadline)
            async with asyncio.timeout_at(cleanup_deadline):
                async with self._account_transaction(
                    principal, workspace_id, sessionmaker, require_period=True, inspection=True,
                    work_deadline=work_deadline, cleanup_deadline=cleanup_deadline,
                    source_kind="browser" if surface == "cabinet_web" else "desktop",
                ) as context:
                    result = await inspect_view(context.db, context.started_at, context.owner)
                    self._check_admission(context)
            return result
        except Exception as error:
            logger.info("result_view_inspection_refused reason=%s", type(error).__name__)
            return None

    async def issue_result_view_proofs(
        self, *, principal, workspace_id, sessionmaker, meeting_id, review, selection,
        secret, surface, work_deadline, cleanup_deadline,
        selected_summary_template_key=None, source_result_id=None,
    ) -> dict[str, str]:
        from twobrain_rec_server.cabinet.result_visibility import (
            issue_result_view_proof,
            load_fresh_result_view_bindings,
        )

        async def inspect(db, started_at, owner):
            bindings = await load_fresh_result_view_bindings(
                db, principal=principal, workspace_id=workspace_id, meeting_id=meeting_id,
                started_at=started_at, selected_summary_template_key=selected_summary_template_key,
                source_result_id=source_result_id, rendered_review=review, rendered_selection=selection,
            )
            proofs = {}
            for key, binding in bindings.items():
                owner.checkpoint()
                proof = issue_result_view_proof(binding, secret=secret, issued_at=datetime.now(UTC))
                owner.checkpoint()
                if proof is not None:
                    proofs[key] = proof
            return proofs

        return await self._inspect_result_view(
            principal=principal, workspace_id=workspace_id, sessionmaker=sessionmaker,
            inspect_view=inspect, surface=surface, work_deadline=work_deadline,
            cleanup_deadline=cleanup_deadline,
        ) or {}

    async def renew_result_view_proof(
        self, *, principal, workspace_id, sessionmaker, meeting_id, proof, secret,
        surface, work_deadline, cleanup_deadline,
        selected_summary_template_key=None, source_result_id=None,
    ) -> str | None:
        from twobrain_rec_server.cabinet.result_visibility import (
            find_result_view_proof_binding,
            issue_result_view_proof,
            load_fresh_result_view_bindings,
        )

        async def inspect(db, started_at, owner):
            bindings = await load_fresh_result_view_bindings(
                db, principal=principal, workspace_id=workspace_id, meeting_id=meeting_id,
                started_at=started_at, selected_summary_template_key=selected_summary_template_key,
                source_result_id=source_result_id,
            )
            binding = find_result_view_proof_binding(
                proof, bindings.values(), secret=secret,
                required_status="expired", clock=lambda: datetime.now(UTC),
                checkpoint=owner.checkpoint,
            )
            if binding is None:
                return None
            renewed = issue_result_view_proof(binding, secret=secret, issued_at=datetime.now(UTC))
            owner.checkpoint()
            return renewed

        return await self._inspect_result_view(
            principal=principal, workspace_id=workspace_id, sessionmaker=sessionmaker,
            inspect_view=inspect, surface=surface, work_deadline=work_deadline,
            cleanup_deadline=cleanup_deadline,
        )


def _parse_occurred_at(value: object) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    raise ValueError("occurred_at must be an ISO-8601 timestamp")
