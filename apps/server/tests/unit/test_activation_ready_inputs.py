"""Assembly of the ready arguments from step results; no files, database or Docker."""

import copy
from datetime import UTC, datetime, timedelta

import pytest

from twobrain_rec_server.product_analytics import activation_operator as operator
from twobrain_rec_server.product_analytics.activation_fence import (
    DIGEST_FIELDS,
    TIME_LIMITS,
    ActivationHold,
)

NOW = datetime(2026, 12, 13, 12, tzinfo=UTC)
BINDING = dict(
    source_sha="a" * 40,
    image_id="sha256:" + "b" * 64,
    cluster_id="123456789",
    db_name="twobrain_rec",
    db_oid=16384,
)
RUNTIME = dict(BINDING, schema_revision="0117_example")


def _copy(digit, finished):
    return dict(
        manifest_sha256=digit * 64,
        manifest=dict(
            binding=dict(BINDING),
            schema_revision="0117_example",
            finished_at=finished.isoformat(),
            disposition_coverage_sha256="1" * 64,
            roles_sha256="2" * 64,
            ledger_invariants_sha256="3" * 64,
        ),
    )


def _arguments():
    latest, companion = _copy("4", NOW - timedelta(hours=2)), _copy("5", NOW - timedelta(days=1))
    return dict(
        backup_set=dict(latest=latest, companion=companion),
        restore=dict(
            receipt_sha256="6" * 64,
            verified_at=NOW - timedelta(hours=1),
            backup_manifest_sha256=latest["manifest_sha256"],
        ),
        retention=dict(receipt_sha256="7" * 64, verified_at=NOW - timedelta(minutes=30)),
        resources=dict(receipt_sha256="8" * 64, verified_at=NOW - timedelta(minutes=10)),
        runtime=dict(RUNTIME),
        now=NOW,
    )


def test_every_ready_field_comes_from_exactly_one_step_result():
    binding, evidence = operator._ready_inputs(**_arguments())
    assert binding == RUNTIME
    assert set(evidence) == operator.READY_EVIDENCE_DIGESTS | operator.READY_EVIDENCE_TIMES
    assert set(evidence) >= set(DIGEST_FIELDS) - {"history_proof_sha256", "initial_receipt_sha256"}
    assert evidence["backup_manifest_sha256"] == "4" * 64
    assert evidence["backup_finished_at"] == NOW - timedelta(hours=2)
    assert (
        evidence["disposition_coverage_sha256"],
        evidence["roles_sha256"],
        evidence["ledger_invariants_sha256"],
    ) == ("1" * 64, "2" * 64, "3" * 64)
    assert (evidence["restore_receipt_sha256"], evidence["retention_receipt_sha256"]) == (
        "6" * 64,
        "7" * 64,
    )
    assert evidence["resource_guard_sha256"] == "8" * 64
    # The result is exactly what the writer's own validation accepts.
    initial = (
        b'{"history_proof_sha256":"%s","lock_dev":1,"lock_ino":2,"started_at":"%s","version":1}'
        % (b"9" * 64, (NOW - timedelta(days=3)).isoformat().encode())
    )
    record = operator._ready_record(
        initial_raw=initial, lock=(1, 2), binding=binding, evidence=evidence, now=NOW
    )
    assert record["status"] == "ready" and record["mode"] == "local_only"


def test_a_restore_of_the_older_verified_copy_is_accepted():
    arguments = _arguments()
    arguments["restore"]["backup_manifest_sha256"] = "5" * 64
    operator._ready_inputs(**arguments)


@pytest.mark.parametrize(
    "mutate,reason",
    [
        (lambda a: a["backup_set"]["companion"].update(manifest_sha256="4" * 64), "not_distinct"),
        (
            lambda a: a["backup_set"]["companion"]["manifest"].update(
                finished_at=(NOW - timedelta(minutes=5)).isoformat()
            ),
            "not_distinct",
        ),
        (
            lambda a: a["backup_set"]["latest"]["manifest"]["binding"].update(source_sha="c" * 40),
            "backup_binding_mismatch",
        ),
        (
            lambda a: a["backup_set"]["latest"]["manifest"]["binding"].update(db_oid=1),
            "backup_binding_mismatch",
        ),
        (
            lambda a: a["backup_set"]["latest"]["manifest"]["binding"].update(extra="x"),
            "backup_binding_mismatch",
        ),
        (
            lambda a: a["backup_set"]["latest"]["manifest"].update(schema_revision="0116_old"),
            "backup_binding_mismatch",
        ),
        (lambda a: a["runtime"].update(cluster_id="999"), "backup_binding_mismatch"),
        (lambda a: a["runtime"].update(db_oid=True), "binding_invalid"),
        (lambda a: a["runtime"].pop("schema_revision"), "binding_invalid"),
        (lambda a: a["restore"].update(backup_manifest_sha256="a" * 64), "restore_copy_mismatch"),
        (lambda a: a["restore"].update(receipt_sha256="x"), "restore_invalid"),
        (lambda a: a["restore"].update(unexpected="x"), "restore_invalid"),
        (lambda a: a["retention"].update(verified_at=NOW + timedelta(seconds=1)), "retention_invalid"),
        (lambda a: a["retention"].update(verified_at=NOW.replace(tzinfo=None)), "retention_invalid"),
        (lambda a: a["resources"].update(receipt_sha256="A" * 64), "resource_invalid"),
        (
            lambda a: a["resources"].update(
                verified_at=NOW - timedelta(seconds=TIME_LIMITS["resource_verified_at"])
            ),
            "evidence_stale",
        ),
        (
            lambda a: a["restore"].update(
                verified_at=NOW - timedelta(seconds=TIME_LIMITS["restore_verified_at"] + 1)
            ),
            "evidence_stale",
        ),
        (
            lambda a: (
                a["backup_set"]["latest"]["manifest"].update(
                    finished_at=(NOW - timedelta(hours=27)).isoformat()
                ),
                a["backup_set"]["companion"]["manifest"].update(
                    finished_at=(NOW - timedelta(days=3)).isoformat()
                ),
            ),
            "evidence_stale",
        ),
        (
            lambda a: a["backup_set"]["latest"]["manifest"].update(roles_sha256="short"),
            "backup_invalid",
        ),
        (lambda a: a["backup_set"]["latest"]["manifest"].pop("disposition_coverage_sha256"), "backup_invalid"),
        (lambda a: a["backup_set"].pop("companion"), "backup_invalid"),
        (lambda a: a.update(now=NOW.replace(tzinfo=None)), "arguments_invalid"),
    ],
)
def test_a_part_that_does_not_fit_the_others_never_reaches_the_writer(mutate, reason):
    arguments = copy.deepcopy(_arguments())
    mutate(arguments)
    with pytest.raises(ActivationHold, match=reason):
        operator._ready_inputs(**arguments)
