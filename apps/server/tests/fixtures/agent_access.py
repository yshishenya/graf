"""A GRAF app with agent access on, under the runtime database role, plus client steps."""

from __future__ import annotations

import asyncio
import base64
import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.integration.test_rls_postgres_policies import (
    _create_probe_role,
    _drop_probe_role,
    _seed_probe_rows,
)
from twobrain_rec_server.agent_access.oauth import Owner
from twobrain_rec_server.auth.sessions import hash_token
from twobrain_rec_server.config import Settings
from twobrain_rec_server.db.models import (
    DiarizationSegment,
    MediaRevision,
    MediaScribeJob,
    Meeting,
    MeetingOutcomeItem,
    MeetingOutcomeSet,
    MeetingSummarySlot,
    ProcessingResult,
    ProcessingWorkflow,
    TranscriptSegment,
)
from twobrain_rec_server.db.tenant_context import (
    MaintenanceTenantContext,
    apply_tenant_context,
    apply_tenant_context_to_connection,
)
from twobrain_rec_server.main import create_app

BASE = "https://graf.example.test"
CALLBACK = "http://127.0.0.1:49152/callback"
VERIFIER = "v" * 64
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
)
MAINTENANCE = MaintenanceTenantContext(
    operation_name="agent_access_maintenance",
    actor_id="agent_access_tests",
    reason_category="test",
    feature_area="security",
)


def run_sql(url: str, statement: str, values: dict | None = None):
    async def run():
        engine = create_async_engine(url)
        try:
            async with engine.begin() as conn:
                await apply_tenant_context_to_connection(conn, MAINTENANCE)
                result = await conn.execute(text(statement), values or {})
                return result.fetchall() if result.returns_rows else result.rowcount
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.fixture
def graf(migrated_postgres_urls) -> Iterator[SimpleNamespace]:
    owner_url = migrated_postgres_urls.migration_url

    async def seed():
        engine = create_async_engine(migrated_postgres_urls.probe_url)
        try:
            return await _seed_probe_rows(engine)
        finally:
            await engine.dispose()

    ids = asyncio.run(seed())
    ids["internal"] = uuid4()
    ids["web_token"] = f"web-{uuid4().hex}"
    run_sql(
        migrated_postgres_urls.probe_url,
        "insert into workspaces (id, organization_id, slug, name) "
        "values (:id, :org, :slug, 'Sign-in')",
        {"id": ids["internal"], "org": ids["org_a"], "slug": ids["internal"].hex},
    )
    run_sql(
        migrated_postgres_urls.probe_url,
        "insert into auth_sessions (id, user_id, workspace_id, device_id, provider, "
        "session_token_hash, expires_at) values (:id, :user, :ws, :device, 'yandex', :hash, "
        "now() + interval '1 hour')",
        {
            "id": uuid4(),
            "user": ids["user_a"],
            "ws": ids["workspace_a"],
            "device": ids["device_a"],
            "hash": hash_token(ids["web_token"]),
        },
    )
    run_sql(
        migrated_postgres_urls.probe_url,
        "insert into auth_session_device_bindings (id, auth_session_id, registered_device_id, "
        "device_state) select :id, id, device_id, 'trusted' from auth_sessions "
        "where session_token_hash = :hash",
        {"id": uuid4(), "hash": hash_token(ids["web_token"])},
    )
    asyncio.run(_drop_probe_role(owner_url, "twobrain_rec_app"))
    role, password = asyncio.run(_create_probe_role(owner_url, role_name="twobrain_rec_app"))
    app_url = (
        make_url(owner_url)
        .set(username=role, password=password)
        .render_as_string(hide_password=False)
    )
    settings = Settings(
        database_url=app_url,
        minio_endpoint="localhost:9000",
        minio_access_key="test",
        minio_secret_key="test",
        minio_bucket="test-bucket",
        public_base_url=BASE,
        web_login_workspace_id=ids["internal"],
        agent_access_enabled=True,
    )
    app = create_app(settings)
    try:
        with TestClient(app, base_url=BASE, follow_redirects=False) as client:
            yield SimpleNamespace(
                client=client,
                ids=ids,
                maintenance_url=migrated_postgres_urls.probe_url,
                sessionmaker=app.state.db_sessionmaker,
                sql=lambda statement, values=None: run_sql(
                    migrated_postgres_urls.probe_url, statement, values
                ),
                owner=Owner(ids["org_a"], ids["workspace_a"], ids["user_a"]),
            )
    finally:
        asyncio.run(_drop_probe_role(owner_url, role))


def register(graf, **extra):
    return graf.client.post(
        "/register", json={"redirect_uris": [CALLBACK], "client_name": "Test agent", **extra}
    )


def authorize(graf, client_id: str, **extra):
    query = {
        "client_id": client_id,
        "response_type": "code",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "state": "state-1",
        "redirect_uri": CALLBACK,
        **extra,
    }
    return graf.client.get("/authorize", params=query)


def query(url: str) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}


def approve(graf, client_id: str, *, redirect_uri: str = CALLBACK) -> str:
    location = authorize(graf, client_id, redirect_uri=redirect_uri).headers["location"]
    assert location.startswith(f"{BASE}/connect-agent?request=")
    provider = graf.client.app.state.agent_oauth
    request_id = UUID(query(location)["request"])
    redirect = graf.client.portal.call(provider.decide, request_id, graf.owner)
    assert query(redirect)["state"] == "state-1"
    return query(redirect)["code"]


def exchange(
    graf, client_id: str, code: str, verifier: str = VERIFIER, *, redirect_uri: str = CALLBACK
):
    return graf.client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )


def refresh(graf, client_id: str, token: str):
    return graf.client.post(
        "/token",
        data={"grant_type": "refresh_token", "client_id": client_id, "refresh_token": token},
    )


def connect(graf, **extra) -> tuple[str, dict]:
    client_id = register(graf, **extra).json()["client_id"]
    response = exchange(graf, client_id, approve(graf, client_id))
    assert response.status_code == 200, response.text
    return client_id, response.json()


def mcp_status(graf, access_token: str | None) -> int:
    headers = {"accept": "application/json, text/event-stream"}
    if access_token:
        headers["authorization"] = f"Bearer {access_token}"
    return graf.client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers
    ).status_code


def call(graf, access_token: str, tool: str, **arguments) -> tuple[bool, object]:
    """One MCP tool call: (True, structured answer) or (False, error text)."""
    response = graf.client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        },
        headers={
            "accept": "application/json, text/event-stream",
            "authorization": f"Bearer {access_token}",
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    if result.get("isError"):
        return False, result["content"][0]["text"]
    return True, result["structuredContent"]


def seed_meeting(
    graf,
    *,
    title: str,
    turns: list[str],
    summary: str | None = "Решили выпустить релиз.",
    workspace: str = "a",
) -> UUID:
    """A processed synthetic meeting with a confirmed transcript and a published summary."""
    ids = graf.ids
    workspace_id = ids[f"workspace_{workspace}"]
    now = datetime.now(UTC)

    async def run() -> UUID:
        engine = create_async_engine(graf.maintenance_url)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                await apply_tenant_context(db, MAINTENANCE)
                meeting = Meeting(
                    workspace_id=workspace_id,
                    created_by_user_id=ids[f"user_{workspace}"],
                    device_id=ids[f"device_{workspace}"],
                    local_recording_id=f"agent-{uuid4().hex}",
                    title=title,
                    started_at=now - timedelta(days=1),
                    duration_seconds=len(turns) * 10,
                    status="ingested_pending_processing",
                    processing_status="processed",
                )
                db.add(meeting)
                await db.flush()
                scope = {"workspace_id": workspace_id, "meeting_id": meeting.id}
                revision = MediaRevision(
                    **scope,
                    local_media_revision_id=uuid4().hex,
                    status="accepted",
                    immutable=True,
                )
                db.add(revision)
                await db.flush()
                workflow = ProcessingWorkflow(
                    **scope,
                    media_revision_id=revision.id,
                    workflow_id=f"processing/{revision.id}",
                    status="processed",
                )
                db.add(workflow)
                await db.flush()
                job = MediaScribeJob(
                    **scope, media_revision_id=revision.id, processing_workflow_id=workflow.id
                )
                db.add(job)
                await db.flush()
                result = ProcessingResult(
                    **scope,
                    media_revision_id=revision.id,
                    mediascribe_job_id=job.id,
                    processing_workflow_id=workflow.id,
                    status="imported",
                    transcript_status="available",
                    diarization_status="available",
                    language="ru",
                    segment_count=len(turns),
                    diarization_segment_count=len(turns),
                    source_result_hash="synthetic",
                    imported_at=now,
                )
                db.add(result)
                await db.flush()
                for number, line in enumerate(turns):
                    segment = {
                        **scope,
                        "processing_result_id": result.id,
                        "sequence": number,
                        "start_seconds": Decimal(number * 10),
                        "end_seconds": Decimal(number * 10 + 10),
                        "text": line,
                        "source_role": "mixed",
                    }
                    db.add(TranscriptSegment(**segment))
                    db.add(DiarizationSegment(**segment, speaker_label=f"Speaker {number % 2 + 1}"))
                if summary:
                    outcome = MeetingOutcomeSet(
                        **scope,
                        processing_result_id=result.id,
                        media_revision_id=revision.id,
                        source_result_hash="synthetic",
                        template_key="graf-auto-v1",
                        status="available",
                        lifecycle_state="active",
                        generator_version="test",
                    )
                    db.add(outcome)
                    await db.flush()
                    db.add(
                        MeetingOutcomeItem(
                            **scope,
                            outcome_set_id=outcome.id,
                            category="summary",
                            sequence=0,
                            state="available",
                            text=summary,
                        )
                    )
                    db.add(
                        MeetingSummarySlot(
                            **scope,
                            template_key="graf-auto-v1",
                            current_outcome_set_id=outcome.id,
                            current_binding_class="verified_complete",
                            is_meeting_default=True,
                            default_resolution_source="explicit_meeting",
                            default_resolution_version="test",
                            default_resolved_at=now,
                        )
                    )
                await db.commit()
                return meeting.id
        finally:
            await engine.dispose()

    return asyncio.run(run())


def share(graf, meeting_id: UUID, *, content_scope: str = "full_meeting") -> UUID:
    """Meeting of workspace B shared personally with user A, without export rights."""
    ids = graf.ids
    grant_id = uuid4()
    values = {"ws": ids["workspace_b"], "user": ids["user_a"]}
    graf.sql(
        "insert into workspace_memberships (workspace_id, user_id, role, status) "
        "values (:ws, :user, 'member', 'active') on conflict do nothing",
        values,
    )
    graf.sql(
        "insert into meeting_share_grants (id, workspace_id, meeting_id, grantee_user_id, "
        "grant_type, audience_type, audience_id, content_scope, status, can_download, "
        "can_export, created_by_user_id, metadata_json) values (:id, :ws, :meeting, :user, "
        "'user', 'user', :user, :scope, 'active', false, false, :owner, '{}')",
        {
            **values,
            "id": grant_id,
            "meeting": meeting_id,
            "scope": content_scope,
            "owner": ids["user_b"],
        },
    )
    return grant_id
