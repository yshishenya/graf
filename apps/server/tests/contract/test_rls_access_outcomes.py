from __future__ import annotations

from twobrain_rec_server.api.problems import (
    tenant_context_missing,
    tenant_mutation_denied,
    tenant_resource_not_found,
    tenant_scope_denied,
)
from twobrain_rec_server.db.rls_validation import RLS_COVERED_TABLES


def test_cross_tenant_read_problem_does_not_confirm_foreign_existence() -> None:
    problem = tenant_resource_not_found()

    assert problem.status == 404
    assert problem.code == "tenant_resource_not_found"
    assert "forbidden" not in problem.title.lower()


def test_cross_tenant_mutation_problem_is_authorization_failure() -> None:
    problem = tenant_mutation_denied()

    assert problem.status == 403
    assert problem.code == "tenant_mutation_denied"


def test_missing_context_problem_is_distinct_from_empty_read() -> None:
    problem = tenant_context_missing()

    assert problem.status == 403
    assert problem.code == "tenant_context_missing"


def test_scope_denial_problem_is_distinct_from_missing_resource() -> None:
    problem = tenant_scope_denied()

    assert problem.status == 403
    assert problem.code == "tenant_scope_denied"


def test_feature_120_export_sources_and_audit_sink_remain_in_rls_inventory() -> None:
    assert {
        "transcript_segments",
        "diarization_segments",
        "meeting_speaker_names",
        "meeting_outcome_sets",
        "meeting_outcome_items",
        "meeting_artifact_policies",
        "meeting_egress_audit_events",
    } <= set(RLS_COVERED_TABLES)
