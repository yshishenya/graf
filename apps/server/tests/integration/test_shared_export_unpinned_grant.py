"""A grant claimed at sign-in has no summary pin and must still export what it can read."""

from __future__ import annotations

import asyncio

from tests.fakes.auth_contexts import WORKSPACE_ID
from tests.fixtures.cabinet import create_ready_meeting
from tests.fixtures.cabinet_access import (
    add_workspace_user,
    auth_headers_for,
    grant_meeting_to_user,
    set_artifact_policy,
)
from tests.integration.test_recording_share_public_link import _seed_external_full_summary


def test_unpinned_grant_exports_only_the_current_default_summary(client) -> None:
    ready_id = create_ready_meeting(client)
    asyncio.run(_seed_external_full_summary(client, ready_id))
    set_artifact_policy(client, ready_id, summary_download="allowed", transcript_download="allowed")
    add_workspace_user(client)
    grant_meeting_to_user(client, ready_id)  # metadata_json={}: no summary_revision

    url = f"/api/v1/cabinet/shared-meetings/{ready_id}/content-exports"
    params = {"workspace_id": str(WORKSPACE_ID)}
    offered = client.get(url, params=params, headers=auth_headers_for())
    assert offered.status_code == 200, offered.text

    def export(outcome_set_id: str):
        return client.post(url, params=params, headers=auth_headers_for(), json={
            "content_scope": "summary",
            "format": "txt",
            "processing_result_id": offered.json()["processing_result_id"],
            "outcome_set_id": outcome_set_id,
        })

    current = export(offered.json()["outcome_set_id"])
    assert current.status_code == 200, current.text
    assert "Сохранённый итог." in current.text
    assert export("00000000-0000-0000-0000-0000000000ff").status_code == 409
