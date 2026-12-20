from __future__ import annotations

import asyncio
import gc
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import SpooledTemporaryFile
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from twobrain_rec_server.api.problems import ProblemDetail
from twobrain_rec_server.api.upload_stream import BoundedUploadBody
from twobrain_rec_server.auth.context import TenantScope
from twobrain_rec_server.cabinet.egress import _bounded_public_stream
from twobrain_rec_server.config import Settings
from twobrain_rec_server.deletion.service import _request_mediascribe_job_deletions
from twobrain_rec_server.domain.statuses import (
    LocalPurgeTaskType,
    MediaRevisionSourceKind,
    SyncConflictState,
    TrackRole,
    UploadSessionStatus,
)
from twobrain_rec_server.ingest import parts as parts_module
from twobrain_rec_server.ingest import store as store_module
from twobrain_rec_server.ingest.desktop_sync import _mark_expired_if_needed
from twobrain_rec_server.ingest.manual_media_upload import accept_manual_media_upload
from twobrain_rec_server.ingest.parts import accept_part, get_session_for_tenant
from twobrain_rec_server.ingest.store import (
    _MAX_RETAINED_CACHE_ENTRIES,
    InMemoryIngestStore,
    UploadSessionRecord,
)
from twobrain_rec_server.storage.minio_client import (
    StorageTransferError,
    _ManagedMinioObjectStream,
)


class _FakeMinioResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self._offset = 0
        self.closed = False
        self.released = False

    def read(self, count: int) -> bytes:
        chunk = self._payload[self._offset : self._offset + count]
        self._offset += len(chunk)
        return chunk

    def close(self) -> None:
        self.closed = True

    def release_conn(self) -> None:
        self.released = True


def test_managed_minio_stream_closes_connection_when_uniterated() -> None:
    response = _FakeMinioResponse(b"0123456789")
    stream = _ManagedMinioObjectStream(response, length=10, chunk_size=4)
    assert not response.closed
    del stream
    gc.collect()
    assert response.closed
    assert response.released


def test_managed_minio_stream_detects_truncated_body_and_closes() -> None:
    response = _FakeMinioResponse(b"01234")
    stream = _ManagedMinioObjectStream(response, length=10, chunk_size=4)
    with pytest.raises(StorageTransferError, match="storage_object_size_mismatch"):
        list(stream)
    assert response.closed
    assert response.released


def test_bounded_public_stream_closes_raw_stream_even_before_iteration() -> None:
    response = _FakeMinioResponse(b"0123456789")
    raw_stream = _ManagedMinioObjectStream(response, length=10, chunk_size=4)
    wrapped = _bounded_public_stream(raw_stream, expected_length=10)
    wrapped.close()
    assert response.closed
    assert response.released


@pytest.mark.asyncio
async def test_accept_part_closes_spooled_stream_on_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spool = SpooledTemporaryFile(max_size=1024, mode="w+b")  # noqa: SIM115
    spool.write(b"abc")
    spool.seek(0)
    bounded = BoundedUploadBody(
        byte_length=3,
        sha256=sha256(b"abc").hexdigest(),
        stream=spool,
    )

    async def cancel_lookup(*_args, **_kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(parts_module, "get_session_for_tenant", cancel_lookup)
    with pytest.raises(asyncio.CancelledError):
        await accept_part(
            settings=Settings(),
            tenant_scope=TenantScope(
                organization_id=uuid4(),
                workspace_id=uuid4(),
                user_id=uuid4(),
                device_id=uuid4(),
            ),
            session_id=uuid4(),
            track_role=TrackRole.MEDIA,
            part_number=0,
            byte_offset=0,
            content_sha256=bounded.sha256,
            data=bounded,
        )
    assert spool.closed


def test_in_memory_ingest_store_bounds_retained_meetings_and_sessions() -> None:
    bounded = InMemoryIngestStore()
    settings = Settings()
    org_id = uuid4()
    workspace_id = uuid4()
    user_id = uuid4()
    device_id = uuid4()

    first_meeting = None
    for index in range(_MAX_RETAINED_CACHE_ENTRIES + 25):
        meeting = bounded.create_or_get_meeting(
            settings=settings,
            organization_id=org_id,
            workspace_id=workspace_id,
            user_id=user_id,
            device_id=device_id,
            local_recording_id=f"rec-{index}",
            duration_seconds=60,
            title=None,
            title_source="generic",
        )
        if first_meeting is None:
            first_meeting = meeting
        bounded.create_upload_session(settings=settings, meeting=meeting)

    assert len(bounded.meetings) == _MAX_RETAINED_CACHE_ENTRIES
    assert len(bounded.sessions) == _MAX_RETAINED_CACHE_ENTRIES
    assert len(bounded.meetings_by_local_id) == _MAX_RETAINED_CACHE_ENTRIES
    assert first_meeting is not None
    assert first_meeting.id not in bounded.meetings
    assert (workspace_id, user_id, "rec-0") not in bounded.meetings_by_local_id


@pytest.mark.asyncio
async def test_get_session_for_tenant_never_resurrects_memory_session_when_db_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings()
    scope = TenantScope(
        organization_id=uuid4(),
        workspace_id=uuid4(),
        user_id=uuid4(),
        device_id=uuid4(),
    )
    meeting = store_module.store.create_or_get_meeting(
        settings=settings,
        organization_id=scope.organization_id,
        workspace_id=scope.workspace_id,
        user_id=scope.user_id,
        device_id=scope.device_id,
        local_recording_id="ghost-check",
        duration_seconds=60,
        title=None,
        title_source="generic",
    )
    cached_session = store_module.store.create_upload_session(settings=settings, meeting=meeting)
    monkeypatch.setattr(
        "twobrain_rec_server.ingest.parts.load_upload_session_record",
        AsyncMock(return_value=None),
    )

    with pytest.raises(ProblemDetail) as exc_info:
        await get_session_for_tenant(cached_session.id, scope, db=object())  # type: ignore[arg-type]
    assert exc_info.value.status == 404
    assert exc_info.value.code == "upload_session_not_found"


@pytest.mark.asyncio
async def test_sync_state_active_unexpired_session_skips_for_update_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock_mock = AsyncMock(side_effect=AssertionError("must not lock unexpired session"))
    monkeypatch.setattr("twobrain_rec_server.ingest.desktop_sync.lock_meeting_fence", lock_mock)
    session = UploadSessionRecord(
        id=uuid4(),
        meeting_id=uuid4(),
        workspace_id=uuid4(),
        organization_id=uuid4(),
        device_id=uuid4(),
        created_by_user_id=uuid4(),
        status=UploadSessionStatus.UPLOADING,
        expires_at=datetime.now(UTC) + timedelta(hours=12),
    )

    conflict = await _mark_expired_if_needed(
        db=object(),  # type: ignore[arg-type]
        meeting=SimpleNamespace(),
        session=session,
    )
    assert conflict.state == SyncConflictState.NONE
    lock_mock.assert_not_called()


@pytest.mark.asyncio
async def test_manual_media_upload_closes_spool_when_meeting_creation_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        playback_normalization_enabled=True,
        playback_normalization_automatic_dispatch_enabled=True,
        processing_enabled=True,
    )
    scope = TenantScope(
        organization_id=uuid4(),
        workspace_id=uuid4(),
        user_id=uuid4(),
        device_id=uuid4(),
    )
    payload = b"RIFF\x24\x00\x00\x00WAVEfmt "
    spool = SpooledTemporaryFile(max_size=1024, mode="w+b")  # noqa: SIM115 - ownership transfers to accept_manual_media_upload
    spool.write(payload)
    spool.seek(0)
    body = BoundedUploadBody(
        stream=spool,
        byte_length=len(payload),
        sha256=sha256(payload).hexdigest(),
    )
    monkeypatch.setattr(
        "twobrain_rec_server.ingest.manual_media_upload.create_or_get_meeting",
        AsyncMock(
            side_effect=ProblemDetail(
                status=409, code="origin_canceled", title="Recording canceled"
            )
        ),
    )

    with pytest.raises(ProblemDetail) as exc_info:
        await accept_manual_media_upload(
            settings=settings,
            tenant_scope=scope,
            db=None,
            storage=object(),
            file=body,
            filename="call.wav",
            content_type="audio/wav",
            duration_seconds=45,
            title="Call",
            local_recording_id="canceled-manual-id",
            temporal_client=None,
            archive_audio=True,
        )
    assert exc_info.value.status == 409
    assert spool.closed


@pytest.mark.asyncio
async def test_mediascribe_job_deletion_runs_best_effort(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    deleted_ids: list[str] = []
    closed = False

    class _FakeClient:
        @classmethod
        def from_settings(
            cls, settings: Settings, *, reuse_connections: bool = False
        ) -> _FakeClient:
            del settings
            assert reuse_connections is True
            return cls()

        async def delete_job(self, job_id: str) -> None:
            deleted_ids.append(job_id)
            if job_id == "job-fail":
                raise RuntimeError("provider unavailable")

        async def aclose(self) -> None:
            nonlocal closed
            closed = True

    monkeypatch.setattr(
        "twobrain_rec_server.mediascribe.client.MediaScribeClient",
        _FakeClient,
    )
    unconfigured = Settings()
    await _request_mediascribe_job_deletions(
        unconfigured,
        external_job_ids=("job-skipped",),
    )
    assert deleted_ids == []

    key_file = tmp_path / "mediascribe.key"
    key_file.write_text("test-key-placeholder\n", encoding="utf-8")
    configured = Settings(
        mediascribe_base_url="https://mediascribe.example.test",
        mediascribe_api_key_file=key_file,
    )
    await _request_mediascribe_job_deletions(
        configured,
        external_job_ids=("job-fail", "job-ok"),
    )
    assert deleted_ids == ["job-fail", "job-ok"]
    assert closed is True


def test_local_purge_task_type_contains_only_active_buffers_type() -> None:
    assert [member.value for member in LocalPurgeTaskType] == ["purge_local_buffers"]
    assert MediaRevisionSourceKind.INITIAL_MIXED_RECORDING.value == "initial_mixed_recording"
    assert TrackRole.MEDIA.value == "media"
