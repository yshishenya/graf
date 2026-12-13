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

NOW = datetime.now(UTC).replace(microsecond=0)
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
        run_id = "4" * 32
        attempt = dict(
            version=1,
            run_id=run_id,
            destination="backup-" + run_id,
            status="completed",
            reason="verified",
            started_at=(NOW - timedelta(hours=3)).isoformat(),
            finished_at=(NOW - timedelta(hours=2)).isoformat(),
            manifest_sha256="4" * 64,
            **BINDING,
        )
        private(directory / "backup-attempt.json", attempt)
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

    def __init__(self, state):
        self.state = state
        self.calls = []
        latest = copy_row("4", NOW - timedelta(hours=2))
        self.values = dict(
            stop_writers={"rec-api": "x"},
            drain={"db_oid": 16384, "other_sessions": 0},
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
            final_guard={"writers_stopped": True, "database_quiet": True},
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
        names.append("final_guard")

        def make(name):
            async def step():
                self.calls.append(name)
                # Admission must already be closed whenever any step starts.
                assert json.loads(self.state.read_bytes())["status"] == "revoked"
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
    steps = Steps(state)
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
        "final_guard",
    ]
    assert result["mode"] == "first"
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
    steps = Steps(state)
    result = run(state, steps, first=False)
    assert steps.calls == [
        "stop_writers",
        "drain",
        "backup_set",
        "restore",
        "retention",
        "resources",
        "runtime",
        "final_guard",
    ]
    assert result["mode"] == "reverify"
    assert (state.parent / "initial.json").read_bytes() == initial_before
    assert read_state(state)["status"] == "ready"
    assert read_state(state)["started_at"] == json.loads(initial_before)["started_at"]


@pytest.mark.parametrize("first", [True, False])
def test_a_missing_or_extra_step_refuses_before_anything_is_touched(tmp_path, first):
    state = make_world(tmp_path, first=first)
    before = state.read_bytes()
    steps = Steps(state)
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
            await operator._activation_chain(fence, steps=Steps(state).build(first=False), now=NOW)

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
    "final_guard",
]


@pytest.mark.parametrize("name", FIRST_ORDER)
def test_any_failing_step_stops_the_run_names_the_step_and_leaves_admission_closed(tmp_path, name):
    state = make_world(tmp_path, first=True)
    steps = Steps(state)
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
    assert not (state.parent / "initial.json").exists()
    marker = json.loads((state.parent / "activation.lock").read_bytes())
    assert marker == {"version": 1, "state": "never_started"}


def test_a_finite_hold_from_a_step_keeps_its_own_reason_and_gets_the_step(tmp_path):
    state = make_world(tmp_path, first=False)
    steps = Steps(state)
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
    steps = Steps(state)

    def reopen():
        state.write_bytes(stale)
        state.chmod(0o600)

    steps.hooks["drain"] = reopen
    with pytest.raises(ActivationHold, match="^activation_operator_not_revoked$"):
        run(state, steps, first=False)
    assert steps.calls == ["stop_writers", "drain"]


def test_the_copy_just_taken_must_be_the_newest_verified_one(tmp_path):
    state = make_world(tmp_path, first=True)
    steps = Steps(state)
    steps.values["backup"]["manifest_sha256"] = "a" * 64
    with pytest.raises(ActivationHold, match="^activation_chain_backup_not_latest$"):
        run(state, steps, first=True)
    assert steps.calls[-1] == "backup_set" and not (state.parent / "initial.json").exists()
    assert read_state(state)["status"] == "revoked"


def test_a_malformed_copy_result_refuses_before_a_start_is_fixed(tmp_path):
    state = make_world(tmp_path, first=True)
    steps = Steps(state)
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
    steps = Steps(state)
    mutate(steps)
    full = reason if reason.startswith("activation_") else "activation_ready_" + reason
    with pytest.raises(ActivationHold, match=f"^{full}$"):
        run(state, steps, first=True)
    assert not (state.parent / "initial.json").exists()
    assert steps.calls[-1] == "final_guard"  # The last look ran; no start was fixed.
    assert read_state(state)["status"] == "revoked"
    assert json.loads((state.parent / "activation.lock").read_bytes()) == {
        "version": 1,
        "state": "never_started",
    }


def test_a_bad_history_proof_does_not_fix_a_start(tmp_path):
    state = make_world(tmp_path, first=True)
    steps = Steps(state)
    steps.values["history_proof"] = "short"
    with pytest.raises(ActivationHold, match="^activation_initial_arguments_invalid$"):
        run(state, steps, first=True)
    assert not (state.parent / "initial.json").exists()
    assert read_state(state)["status"] == "revoked"


def test_cancellation_propagates_and_leaves_admission_closed(tmp_path):
    state = make_world(tmp_path, first=False)
    steps = Steps(state)
    steps.failures["retention"] = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        run(state, steps, first=False)
    assert read_state(state)["status"] == "revoked"
    assert steps.calls[-1] == "retention"


def test_a_failed_first_run_leaves_the_next_run_free_to_start_again(tmp_path):
    state = make_world(tmp_path, first=True)
    failing = Steps(state)
    failing.failures["resources"] = RuntimeError("synthetic")
    with pytest.raises(ActivationHold):
        run(state, failing, first=True)
    # No start was fixed, so a clean run can still be the first period.
    assert run(state, Steps(state), first=True)["mode"] == "first"
    assert read_state(state)["status"] == "ready"


def reopen_by(state):
    stale = state.read_bytes()

    def hook():
        state.write_bytes(stale)
        state.chmod(0o600)

    return hook


def test_a_step_that_reopens_admission_leaves_it_closed_after_the_run(tmp_path):
    state = make_world(tmp_path, first=False)
    steps = Steps(state)
    steps.hooks["drain"] = reopen_by(state)
    steps.hooks["drain"]()  # Prime: the file is a ready-looking record again.
    with pytest.raises(ActivationHold) as caught:
        run(state, steps, first=False)
    assert str(caught.value) == "activation_operator_not_revoked" and caught.value.step == "drain"
    assert read_state(state)["status"] == "revoked"


def test_a_run_that_cannot_revoke_removes_the_old_ready_file(tmp_path, monkeypatch):
    state = make_world(tmp_path, first=False)
    from twobrain_rec_server.product_analytics.activation_fence import ActivationFence

    calls = []
    original = ActivationFence.revoke

    def failing(self):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("synthetic disk full")
        return original(self)

    monkeypatch.setattr(ActivationFence, "revoke", failing)
    with pytest.raises(ActivationHold, match="^activation_chain_revoke_unverified$"):
        run(state, Steps(state), first=False)
    assert read_state(state)["status"] == "revoked"


@pytest.mark.parametrize("error", [KeyboardInterrupt, asyncio.CancelledError])
@pytest.mark.parametrize("name", ["drain", "backup", "final_guard", "history_proof"])
def test_interrupts_and_cancellation_close_admission_in_the_first_period_too(tmp_path, error, name):
    state = make_world(tmp_path, first=True)
    steps = Steps(state)
    steps.failures[name] = error()
    with pytest.raises(error):
        run(state, steps, first=True)
    assert read_state(state)["status"] == "revoked"


def test_a_foreign_hold_with_unsafe_text_is_replaced_by_a_finite_reason(tmp_path):
    state = make_world(tmp_path, first=False)
    steps = Steps(state)
    steps.failures["runtime"] = ActivationHold("password=hunter2 at /private/path")
    with pytest.raises(ActivationHold) as caught:
        run(state, steps, first=False)
    assert str(caught.value) == "activation_chain_runtime_unverified"
    assert caught.value.__context__ is None and caught.value.__cause__ is None


@pytest.mark.parametrize("name", ["stop_writers", "drain", "final_guard"])
@pytest.mark.parametrize(
    "value", [None, {}, False, "ok", {"writers_stopped": False, "database_quiet": True}]
)
def test_the_guard_steps_must_return_a_real_result(tmp_path, name, value):
    if name != "final_guard" and isinstance(value, dict) and value:
        pytest.skip("only the final guard has these fields")
    state = make_world(tmp_path, first=False)
    steps = Steps(state)
    steps.values[name] = value
    with pytest.raises(ActivationHold, match="^activation_chain_step_result_invalid$"):
        run(state, steps, first=False)
    assert read_state(state)["status"] == "revoked"


def test_a_reverify_with_an_old_copy_refuses_before_any_writer_is_stopped(tmp_path):
    state = make_world(tmp_path, first=False)
    attempt = json.loads((state.parent / "backup-attempt.json").read_bytes())
    attempt["started_at"] = (NOW - timedelta(hours=31)).isoformat()
    attempt["finished_at"] = (NOW - timedelta(hours=30)).isoformat()
    private(state.parent / "backup-attempt.json", attempt)
    steps = Steps(state)
    with pytest.raises(ActivationHold, match="^activation_chain_backup_stale$") as caught:
        run(state, steps, first=False)
    assert caught.value.step == "reverify_check"
    # Closed, but nothing was stopped: the run could not have succeeded anyway.
    assert steps.calls == [] and read_state(state)["status"] == "revoked"


def test_a_reverify_keeps_an_hour_of_margin_before_the_limit(tmp_path):
    state = make_world(tmp_path, first=False)
    attempt = json.loads((state.parent / "backup-attempt.json").read_bytes())
    attempt["started_at"] = (NOW - timedelta(hours=26)).isoformat()
    attempt["finished_at"] = (NOW - timedelta(hours=25, minutes=30)).isoformat()
    private(state.parent / "backup-attempt.json", attempt)
    steps = Steps(state)
    with pytest.raises(ActivationHold, match="^activation_chain_backup_stale$"):
        run(state, steps, first=False)
    assert steps.calls == []


def test_the_drained_database_must_be_the_one_the_runtime_describes(tmp_path):
    state = make_world(tmp_path, first=False)
    steps = Steps(state)
    steps.values["drain"]["db_oid"] = 99999
    with pytest.raises(ActivationHold, match="^activation_chain_drain_mismatch$") as caught:
        run(state, steps, first=False)
    assert caught.value.step == "drain_binding" and steps.calls[-1] == "final_guard"
    assert read_state(state)["status"] == "revoked"


def test_the_final_guard_is_the_last_step_in_both_modes(tmp_path):
    for first in (True, False):
        sub = tmp_path / str(first)
        sub.mkdir()
        state = make_world(sub, first=first)
        steps = Steps(state)
        run(state, steps, first=first)
        assert steps.calls[-1] == "final_guard"


def test_refusals_before_the_first_change_name_the_precheck_step(tmp_path):
    state = make_world(tmp_path, first=True)
    private(state.parent / "initial.json", {"version": 1})
    with pytest.raises(ActivationHold) as caught:
        run(state, Steps(state), first=True)
    assert caught.value.step == "precheck"


def test_a_failing_withdraw_names_the_stage_that_failed(tmp_path, monkeypatch):
    state = make_world(tmp_path, first=False)
    steps = Steps(state)
    steps.failures["retention"] = RuntimeError("synthetic")

    def broken(fence):
        raise ActivationHold("activation_operator_withdraw_failed")

    monkeypatch.setattr(operator, "_withdraw_ready", broken)
    with pytest.raises(ActivationHold, match="^activation_operator_withdraw_failed$") as caught:
        run(state, steps, first=False)
    assert caught.value.step == "retention"


def test_a_reverify_whose_initial_file_is_gone_refuses_before_any_writer_is_stopped(tmp_path):
    state = make_world(tmp_path, first=False)
    (state.parent / "initial.json").unlink()
    steps = Steps(state)
    with pytest.raises(ActivationHold, match="^activation_file_untrusted$") as caught:
        run(state, steps, first=False)
    assert caught.value.step == "reverify_check"
    assert steps.calls == [] and read_state(state)["status"] == "revoked"


def test_a_reverify_without_any_copy_attempt_refuses_before_any_writer_is_stopped(tmp_path):
    state = make_world(tmp_path, first=False)
    (state.parent / "backup-attempt.json").unlink()
    steps = Steps(state)
    with pytest.raises(ActivationHold, match="^activation_operator_backup_attempt_missing$"):
        run(state, steps, first=False)
    assert steps.calls == [] and read_state(state)["status"] == "revoked"


def test_a_first_period_with_a_stray_initial_file_refuses_before_anything_is_stopped(tmp_path):
    state = make_world(tmp_path, first=True)
    private(state.parent / "initial.json", {"version": 1})
    steps = Steps(state)
    with pytest.raises(ActivationHold, match="^activation_chain_initial_exists$"):
        run(state, steps, first=True)
    assert steps.calls == []


def test_the_real_clock_is_used_when_no_time_is_given(tmp_path):
    state = make_world(tmp_path, first=True)
    steps = Steps(state)
    real = datetime.now(UTC)
    steps.values["backup_set"]["latest"]["manifest"]["finished_at"] = (
        real - timedelta(hours=2)
    ).isoformat()
    steps.values["backup_set"]["companion"]["manifest"]["finished_at"] = (
        real - timedelta(days=1)
    ).isoformat()
    steps.values["restore"]["verified_at"] = real - timedelta(hours=1)
    steps.values["retention"]["verified_at"] = real - timedelta(minutes=5)
    steps.values["resources"]["verified_at"] = real - timedelta(minutes=5)

    async def go():
        with activation_fence(state, owner_uid=os.geteuid(), exclusive=True) as fence:
            return await operator._activation_chain(fence, steps=steps.build(first=True))

    assert asyncio.run(go())["mode"] == "first"
    started = datetime.fromisoformat(
        json.loads((state.parent / "initial.json").read_bytes())["started_at"]
    )
    assert started >= real


WHO = dict(oid=16384, cluster_id="123456789")


def connection_limit_world(tmp_path):
    state = make_world(tmp_path, first=True)
    # A revoked state is what the real export window starts from.
    with activation_fence(state, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
    return state


def test_the_original_connection_limit_is_kept_durably_and_never_replaced(tmp_path):
    state = connection_limit_world(tmp_path)
    with activation_fence(state, owner_uid=os.geteuid(), exclusive=True) as fence:
        assert operator._remembered_connection_limit(fence, **WHO) is None
        operator._remember_connection_limit(fence, 100, **WHO)
        operator._remember_connection_limit(fence, 100, **WHO)  # The same value again is fine.
        assert operator._remembered_connection_limit(fence, **WHO) == 100
        with pytest.raises(ActivationHold, match="^activation_operator_export_limit_changed$"):
            operator._remember_connection_limit(fence, -1, **WHO)
        for bad in (0, -2, True, "100", None):
            with pytest.raises(ActivationHold, match="^activation_operator_export_limit_invalid$"):
                operator._remember_connection_limit(fence, bad, **WHO)
        assert operator._remembered_connection_limit(fence, **WHO) == 100
    mode = (state.parent / "connection-limit.json").stat().st_mode & 0o777
    assert mode == 0o600


@pytest.mark.parametrize(
    "content",
    [
        b"{",
        b'{"version":1}',
        b'{"version":1,"original_connection_limit":5}',
        b'{"version":1,"original_connection_limit":0,"db_oid":16384,"cluster_id":"123456789"}',
        b'{"version":1,"original_connection_limit":true,"db_oid":16384,"cluster_id":"123456789"}',
        b'{"version":2,"original_connection_limit":5,"db_oid":16384,"cluster_id":"123456789"}',
        b'{"version":1,"original_connection_limit":5,"db_oid":"x","cluster_id":"123456789"}',
        b'{"version":1,"original_connection_limit":5,"db_oid":16384,"cluster_id":"123456789","x":1}',
    ],
)
def test_a_damaged_limit_file_is_refused_not_guessed(tmp_path, content):
    state = connection_limit_world(tmp_path)
    private(state.parent / "connection-limit.json", content)
    with (
        activation_fence(state, owner_uid=os.geteuid(), exclusive=True) as fence,
        pytest.raises(ActivationHold),
    ):
        operator._remembered_connection_limit(fence, **WHO)


@pytest.mark.parametrize(
    "who",
    [dict(oid=1, cluster_id="123456789"), dict(oid=16384, cluster_id="other")],
)
def test_a_limit_file_from_another_database_or_cluster_is_refused(tmp_path, who):
    state = connection_limit_world(tmp_path)
    with activation_fence(state, owner_uid=os.geteuid(), exclusive=True) as fence:
        operator._remember_connection_limit(fence, 100, **WHO)
        with pytest.raises(ActivationHold, match="^activation_operator_export_limit_foreign$"):
            operator._remembered_connection_limit(fence, **who)
        with pytest.raises(ActivationHold, match="^activation_operator_export_limit_foreign$"):
            operator._remember_connection_limit(fence, 100, **who)
