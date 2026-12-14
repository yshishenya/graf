from __future__ import annotations

from twobrain_rec_server.readiness.default_evidence import build_default_evidence
from twobrain_rec_server.readiness.feature_ids import FEATURE_099_ID


def test_feature_099_default_evidence_caps_claim_at_worker_capability() -> None:
    evidence = build_default_evidence(
        "2026-07-14T00:00:00Z",
        "candidate-sha",
        feature=FEATURE_099_ID,
    )
    item = next(row for row in evidence if row.id == "feature-099-media-worker-capability")

    assert item.scope.startswith("Capability-only")
    assert any("does not prove" in limitation for limitation in item.limitations)
    serialized = item.model_dump_json()
    for forbidden in ("meeting_title", "filename", "object_key", "transcript"):
        assert forbidden not in serialized
