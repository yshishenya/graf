"""Assembly of the ready arguments from step results; no files, database or Docker."""

import copy
from datetime import UTC, datetime, timedelta, timezone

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
        destination="backup-" + digit * 32,
        identity=(1, int(digit)),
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
    # The older copy was finished a day ago; restoring it before the newest copy
    # was finished is the case the 30 day limit exists for.
    arguments["restore"].update(
        backup_manifest_sha256="5" * 64, verified_at=NOW - timedelta(hours=5)
    )
    operator._ready_inputs(**arguments)


def test_a_restore_exactly_when_its_copy_finished_is_accepted():
    arguments = _arguments()
    arguments["restore"]["verified_at"] = NOW - timedelta(hours=2)
    operator._ready_inputs(**arguments)


def test_the_older_copy_may_come_from_an_older_build_and_schema():
    arguments = _arguments()
    older = arguments["backup_set"]["companion"]["manifest"]
    older["binding"].update(source_sha="c" * 40, image_id="sha256:" + "d" * 64)
    older["schema_revision"] = "0116_old"
    operator._ready_inputs(**arguments)


def test_restore_boundaries_and_other_offsets_are_exact():
    arguments = _arguments()
    arguments["restore"]["verified_at"] = NOW - timedelta(
        seconds=TIME_LIMITS["restore_verified_at"]
    )
    arguments["restore"]["backup_manifest_sha256"] = "5" * 64
    arguments["backup_set"]["companion"]["manifest"]["finished_at"] = (
        NOW - timedelta(days=31)
    ).isoformat()
    operator._ready_inputs(**arguments)
    # Only UTC counts: the same moment in another offset is refused.
    arguments["retention"]["verified_at"] = (NOW - timedelta(minutes=1)).astimezone(
        timezone(timedelta(hours=3))
    )
    with pytest.raises(ActivationHold, match="^activation_ready_retention_invalid$"):
        operator._ready_inputs(**arguments)


@pytest.mark.parametrize(
    "mutate,reason",
    [
        (
            lambda a: a["backup_set"]["companion"].update(manifest_sha256="4" * 64),
            "backup_not_distinct",
        ),
        (
            lambda a: a["backup_set"]["companion"]["manifest"].update(
                finished_at=(NOW - timedelta(minutes=5)).isoformat()
            ),
            "backup_not_distinct",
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
        (
            lambda a: a["retention"].update(verified_at=NOW + timedelta(seconds=1)),
            "retention_invalid",
        ),
        (
            lambda a: a["retention"].update(verified_at=NOW.replace(tzinfo=None)),
            "retention_invalid",
        ),
        (lambda a: a["resources"].update(receipt_sha256="A" * 64), "resource_invalid"),
        (
            lambda a: a["resources"].update(
                verified_at=NOW - timedelta(seconds=TIME_LIMITS["resource_verified_at"])
            ),
            "activation_evidence_stale",
        ),
        (
            lambda a: (
                a["restore"].update(
                    backup_manifest_sha256="5" * 64,
                    verified_at=NOW - timedelta(seconds=TIME_LIMITS["restore_verified_at"] + 1),
                ),
                a["backup_set"]["companion"]["manifest"].update(
                    finished_at=(NOW - timedelta(days=40)).isoformat()
                ),
            ),
            "activation_evidence_stale",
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
            "activation_evidence_stale",
        ),
        (
            lambda a: a["backup_set"]["latest"]["manifest"].update(roles_sha256="short"),
            "backup_invalid",
        ),
        (
            lambda a: a["backup_set"]["latest"]["manifest"].pop("disposition_coverage_sha256"),
            "backup_invalid",
        ),
        (lambda a: a["backup_set"].pop("companion"), "backup_invalid"),
        (lambda a: a.update(now=NOW.replace(tzinfo=None)), "arguments_invalid"),
        # The older copy is bound to this cluster and database too.
        (
            lambda a: a["backup_set"]["companion"]["manifest"]["binding"].update(cluster_id="999"),
            "backup_binding_mismatch",
        ),
        (
            lambda a: a["backup_set"]["companion"]["manifest"]["binding"].update(db_oid=7),
            "backup_binding_mismatch",
        ),
        (
            lambda a: a["backup_set"]["companion"]["manifest"]["binding"].update(db_name="other"),
            "backup_binding_mismatch",
        ),
        # Types are compared too: a bool or a float is never the database number.
        (
            lambda a: a["backup_set"]["latest"]["manifest"]["binding"].update(db_oid=16384.0),
            "backup_binding_mismatch",
        ),
        (
            lambda a: a["backup_set"]["companion"]["manifest"]["binding"].update(db_oid=16384.0),
            "backup_binding_mismatch",
        ),
        # A restore of the older copy needs that copy to match the whole binding.
        (
            lambda a: (
                a["restore"].update(backup_manifest_sha256="5" * 64),
                a["backup_set"]["companion"]["manifest"].update(schema_revision="0116_old"),
            ),
            "restore_copy_mismatch",
        ),
        # A restore cannot predate the copy it claims to restore.
        (
            lambda a: a["restore"].update(verified_at=NOW - timedelta(hours=3)),
            "restore_copy_mismatch",
        ),
        (
            lambda a: (
                a["restore"].update(
                    backup_manifest_sha256="5" * 64, verified_at=NOW - timedelta(days=2)
                ),
            ),
            "restore_copy_mismatch",
        ),
        # A wrong-shaped digest is a plain refusal, not a crash.
        (lambda a: a["restore"].update(backup_manifest_sha256=["x"]), "restore_invalid"),
        (lambda a: a["restore"].update(backup_manifest_sha256={}), "restore_invalid"),
        # A missing or garbage finish time names the copy, not a timestamp.
        (
            lambda a: a["backup_set"]["companion"]["manifest"].pop("finished_at"),
            "backup_invalid",
        ),
        (
            lambda a: a["backup_set"]["latest"]["manifest"].update(finished_at="yesterday"),
            "backup_invalid",
        ),
        (
            lambda a: a["backup_set"]["latest"]["manifest"].update(finished_at=12),
            "backup_invalid",
        ),
        # Two copies of the same place, or one digest reused for different steps.
        (
            lambda a: (
                a["backup_set"]["latest"].update(destination="backup-" + "a" * 32),
                a["backup_set"]["companion"].update(destination="backup-" + "a" * 32),
            ),
            "backup_not_distinct",
        ),
        (
            lambda a: a["backup_set"]["companion"]["manifest"].update(
                finished_at=a["backup_set"]["latest"]["manifest"]["finished_at"]
            ),
            "backup_not_distinct",
        ),
        (
            lambda a: a["backup_set"]["companion"].update(
                identity=list(a["backup_set"]["latest"]["identity"])
            ),
            "backup_not_distinct",
        ),
        (lambda a: a["backup_set"]["latest"].pop("destination"), "backup_invalid"),
        (lambda a: a["backup_set"]["companion"].pop("identity"), "backup_invalid"),
        (lambda a: a["backup_set"]["latest"].update(identity=(1,)), "backup_invalid"),
        (lambda a: a["retention"].update(receipt_sha256="6" * 64), "evidence_invalid"),
        (lambda a: a["resources"].update(receipt_sha256="4" * 64), "evidence_invalid"),
    ],
)
def test_a_part_that_does_not_fit_the_others_never_reaches_the_writer(mutate, reason):
    arguments = copy.deepcopy(_arguments())
    mutate(arguments)
    full = reason if reason.startswith("activation_") else "activation_ready_" + reason
    with pytest.raises(ActivationHold, match=f"^{full}$"):
        operator._ready_inputs(**arguments)
