"""The ordered run to ready: real private files, fake steps; no database or Docker."""

import asyncio
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta

import pytest

from twobrain_rec_server.product_analytics import activation_operator as operator
from twobrain_rec_server.product_analytics.activation_fence import (
    DIGEST_FIELDS,
    READY_FIELDS,
    ActivationHold,
    activation_fence,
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


def private(path, value):
    path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
    path.chmod(0o600)


def make_world(tmp_path, *, first):
    directory = (tmp_path / "operator").resolve()
    directory.mkdir(mode=0o700)
    lock = directory / "activation.lock"
    private(lock, b"permanent")
    info = lock.stat()
    state = directory / "state.json"
    if first:
        private(lock, {"version": 1, "state": "never_started"})
    else:
        initial = dict(
            version=1,
            started_at=(NOW - timedelta(days=1)).isoformat(),
            lock_dev=info.st_dev,
            lock_ino=info.st_ino,
            history_proof_sha256="c" * 64,
        )
        private(directory / "initial.json", initial)
        private(
            lock,
            dict(
                version=1,
                state="attempted",
                initial_sha256=hashlib.sha256(
                    (directory / "initial.json").read_bytes()
                ).hexdigest(),
            ),
        )
    # A stale ready record that an earlier run left; the chain must close it first.
    stale = dict.fromkeys(READY_FIELDS)
    stale.update(
        status="ready",
        mode="local_only",
        reason="verified",
        lock_dev=info.st_dev,
        lock_ino=info.st_ino,
    )
    private(state, stale)
    return state


def copy_row(digit, finished, binding=BINDING):
    return dict(
        destination="backup-" + digit * 32,
        identity=(1, int(digit)),
        manifest_sha256=digit * 64,
        manifest=dict(
            binding=dict(binding),
            schema_revision="0117_example",
            finished_at=finished.isoformat(),
            disposition_coverage_sha256="1" * 64,
            roles_sha256="2" * 64,
            ledger_invariants_sha256="3" * 64,
        ),
    )


class Steps:
    """Records the call order; each value can be replaced or made to fail."""

    def __init__(self):
        self.calls = []
        latest = copy_row("4", NOW - timedelta(hours=2))
        self.values = dict(
            stop_writers={"rec-api": "x"},
            drain={"other_sessions": 0},
            backup=dict(
                destination=latest["destination"],
                manifest_sha256=latest["manifest_sha256"],
                original_connection_limit=-1,
            ),
            backup_set=dict(latest=latest, companion=copy_row("5", NOW - timedelta(days=1))),
            restore=dict(
                receipt_sha256="6" * 64,
                verified_at=NOW - timedelta(hours=1),
                backup_manifest_sha256=latest["manifest_sha256"],
            ),
            retention=dict(receipt_sha256="7" * 64, verified_at=NOW - timedelta(minutes=30)),
            resources=dict(receipt_sha256="8" * 64, verified_at=NOW - timedelta(minutes=10)),
            runtime=dict(RUNTIME),
            history_proof="9" * 64,
        )
        self.failures = {}
        self.hooks = {}

    def build(self, *, first):
        names = [
            "stop_writers",
            "drain",
            "backup_set",
            "restore",
            "retention",
            "resources",
            "runtime",
        ]
        if first:
            names += ["backup", "history_proof"]

        def make(name):
            async def step():
                self.calls.append(name)
                if name in self.hooks:
                    self.hooks[name]()
                if name in self.failures:
                    raise self.failures[name]
                return self.values[name]

            return step

        return {name: make(name) for name in names}


def run(state, steps, *, first, **kwargs):
    async def go():
        with activation_fence(state, owner_uid=os.geteuid(), exclusive=True) as fence:
            return await operator._activation_chain(
                fence, steps=steps.build(first=first), now=NOW, **kwargs
            )

    return asyncio.run(go())


def read_state(state):
    return json.loads(state.read_bytes())


def test_first_period_runs_every_step_in_order_and_ends_with_one_ready_receipt(tmp_path):
    state = make_world(tmp_path, first=True)
    steps = Steps()
    result = run(state, steps, first=True)
    # The copy is taken before it is verified; T0 is fixed only after every check.
    assert steps.calls == [
        "stop_writers",
        "drain",
        "backup",
        "backup_set",
        "restore",
        "retention",
        "resources",
        "runtime",
        "history_proof",
    ]
    assert result["mode"] == "first" and result["original_connection_limit"] == -1
    assert result["completed"] == steps.calls
    record = read_state(state)
    assert record["status"] == "ready" and record["mode"] == "local_only"
    assert result["ready_receipt_sha256"] == hashlib.sha256(state.read_bytes()).hexdigest()
    initial = json.loads((state.parent / "initial.json").read_bytes())
    assert initial["started_at"] == NOW.isoformat() and initial["history_proof_sha256"] == "9" * 64
    assert all(record[key] for key in DIGEST_FIELDS)
    with activation_fence(state, owner_uid=os.geteuid(), readonly=False) as fence:
        expected = dict(RUNTIME)
        assert fence.read_ready(expected=expected, now=NOW)["verified_at"] == NOW.isoformat()


def test_a_later_run_reverifies_the_existing_set_and_never_takes_a_copy_or_a_new_start(tmp_path):
    state = make_world(tmp_path, first=False)
    initial_before = (state.parent / "initial.json").read_bytes()
    steps = Steps()
    result = run(state, steps, first=False)
    assert steps.calls == [
        "stop_writers",
        "drain",
        "backup_set",
        "restore",
        "retention",
        "resources",
        "runtime",
    ]
    assert result["mode"] == "reverify" and result["original_connection_limit"] is None
    assert (state.parent / "initial.json").read_bytes() == initial_before
    assert read_state(state)["status"] == "ready"
    assert read_state(state)["started_at"] == json.loads(initial_before)["started_at"]


@pytest.mark.parametrize("first", [True, False])
def test_a_missing_or_extra_step_refuses_before_anything_is_touched(tmp_path, first):
    state = make_world(tmp_path, first=first)
    before = state.read_bytes()
    steps = Steps()
    for mutate in ("missing", "extra"):
        built = steps.build(first=first)
        if mutate == "missing":
            built.pop("resources")
        else:
            built["backup" if not first else "unknown"] = built["drain"]

        async def go(built=built):
            with activation_fence(state, owner_uid=os.geteuid(), exclusive=True) as fence:
                await operator._activation_chain(fence, steps=built, now=NOW)

        with pytest.raises(ActivationHold, match="^activation_chain_steps_invalid$"):
            asyncio.run(go())
        assert state.read_bytes() == before and steps.calls == []


def test_a_shared_fence_cannot_run_the_chain(tmp_path):
    state = make_world(tmp_path, first=False)

    async def go():
        with activation_fence(state, owner_uid=os.geteuid(), readonly=False) as fence:
            await operator._activation_chain(fence, steps=Steps().build(first=False), now=NOW)

    with pytest.raises(ActivationHold, match="^activation_exclusive_required$"):
        asyncio.run(go())


FIRST_ORDER = [
    "stop_writers",
    "drain",
    "backup",
    "backup_set",
    "restore",
    "retention",
    "resources",
    "runtime",
    "history_proof",
]


@pytest.mark.parametrize("name", FIRST_ORDER)
def test_any_failing_step_stops_the_run_names_the_step_and_leaves_admission_closed(tmp_path, name):
    state = make_world(tmp_path, first=True)
    steps = Steps()
    steps.failures[name] = RuntimeError("password=hunter2 /private/path")
    with pytest.raises(ActivationHold) as caught:
        run(state, steps, first=True)
    assert str(caught.value) == f"activation_chain_{name}_unverified" and caught.value.step == name
    assert "hunter2" not in repr(caught.value) and "private" not in str(caught.value)
    # Nothing after the failed step ran, and the stale ready record is gone.
    assert steps.calls == FIRST_ORDER[: FIRST_ORDER.index(name) + 1]
    record = read_state(state)
    assert record["status"] == "revoked" and record["reason"] == "operator_revoked"
    # T0 is never fixed unless every check passed.
    assert not (state.parent / "initial.json").exists() or name == "history_proof"
    marker = json.loads((state.parent / "activation.lock").read_bytes())
    assert marker == {"version": 1, "state": "never_started"}


def test_a_finite_hold_from_a_step_keeps_its_own_reason_and_gets_the_step(tmp_path):
    state = make_world(tmp_path, first=False)
    steps = Steps()
    steps.failures["restore"] = ActivationHold("activation_operator_rehearsal_unverified")
    with pytest.raises(
        ActivationHold, match="^activation_operator_rehearsal_unverified$"
    ) as caught:
        run(state, steps, first=False)
    assert caught.value.step == "restore"
    assert read_state(state)["status"] == "revoked"


def test_a_step_that_reopens_admission_is_caught_after_that_step(tmp_path):
    state = make_world(tmp_path, first=False)
    stale = state.read_bytes()
    steps = Steps()

    def reopen():
        state.write_bytes(stale)
        state.chmod(0o600)

    steps.hooks["drain"] = reopen
    with pytest.raises(ActivationHold, match="^activation_operator_not_revoked$"):
        run(state, steps, first=False)
    assert steps.calls == ["stop_writers", "drain"]


def test_the_copy_just_taken_must_be_the_newest_verified_one(tmp_path):
    state = make_world(tmp_path, first=True)
    steps = Steps()
    steps.values["backup"]["manifest_sha256"] = "a" * 64
    with pytest.raises(ActivationHold, match="^activation_chain_backup_not_latest$"):
        run(state, steps, first=True)
    assert steps.calls[-1] == "runtime" and not (state.parent / "initial.json").exists()
    assert read_state(state)["status"] == "revoked"


def test_a_malformed_copy_result_refuses_before_a_start_is_fixed(tmp_path):
    state = make_world(tmp_path, first=True)
    steps = Steps()
    steps.values["backup"] = {"destination": "x"}
    with pytest.raises(ActivationHold, match="^activation_chain_backup_invalid$"):
        run(state, steps, first=True)
    assert not (state.parent / "initial.json").exists()


@pytest.mark.parametrize(
    "mutate,reason",
    [
        (lambda s: s.values["runtime"].update(cluster_id="999"), "backup_binding_mismatch"),
        (
            lambda s: s.values["restore"].update(backup_manifest_sha256="a" * 64),
            "restore_copy_mismatch",
        ),
        (
            lambda s: s.values["retention"].update(verified_at=NOW + timedelta(hours=1)),
            "retention_invalid",
        ),
        (
            lambda s: s.values["resources"].update(verified_at=NOW - timedelta(days=2)),
            "activation_evidence_stale",
        ),
    ],
)
def test_parts_that_do_not_fit_stop_the_run_before_a_start_is_fixed(tmp_path, mutate, reason):
    state = make_world(tmp_path, first=True)
    steps = Steps()
    mutate(steps)
    full = reason if reason.startswith("activation_") else "activation_ready_" + reason
    with pytest.raises(ActivationHold, match=f"^{full}$"):
        run(state, steps, first=True)
    assert not (state.parent / "initial.json").exists()
    assert "history_proof" not in steps.calls
    assert read_state(state)["status"] == "revoked"
    assert json.loads((state.parent / "activation.lock").read_bytes()) == {
        "version": 1,
        "state": "never_started",
    }


def test_a_bad_history_proof_does_not_fix_a_start(tmp_path):
    state = make_world(tmp_path, first=True)
    steps = Steps()
    steps.values["history_proof"] = "short"
    with pytest.raises(ActivationHold, match="^activation_initial_arguments_invalid$"):
        run(state, steps, first=True)
    assert not (state.parent / "initial.json").exists()
    assert read_state(state)["status"] == "revoked"


def test_cancellation_propagates_and_leaves_admission_closed(tmp_path):
    state = make_world(tmp_path, first=False)
    steps = Steps()
    steps.failures["retention"] = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        run(state, steps, first=False)
    assert read_state(state)["status"] == "revoked"
    assert steps.calls[-1] == "retention"


def test_a_failed_first_run_leaves_the_next_run_free_to_start_again(tmp_path):
    state = make_world(tmp_path, first=True)
    failing = Steps()
    failing.failures["resources"] = RuntimeError("synthetic")
    with pytest.raises(ActivationHold):
        run(state, failing, first=True)
    # No start was fixed, so a clean run can still be the first period.
    assert run(state, Steps(), first=True)["mode"] == "first"
    assert read_state(state)["status"] == "ready"
