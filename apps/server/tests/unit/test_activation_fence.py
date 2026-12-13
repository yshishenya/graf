"""Real private files and independent processes; no database/provider access."""

import hashlib
import json
import os
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from twobrain_rec_server.product_analytics.activation_fence import (
    DIGEST_FIELDS,
    READY_FIELDS,
    ActivationHold,
    activation_fence,
)

NOW = datetime(2026, 10, 29, 12, tzinfo=UTC)


def private(path, value):
    path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
    path.chmod(0o600)


@pytest.fixture
def state(tmp_path):
    directory = (tmp_path / "operator").resolve()
    directory.mkdir(mode=0o700)
    path = directory / "state.json"
    lock = directory / "activation.lock"
    private(lock, b"permanent")
    info = lock.stat()
    expected = dict(source_sha="a" * 40, image_id="sha256:" + "b" * 64,
                    cluster_id="123456789", db_name="synthetic", db_oid=123,
                    schema_revision="0106_activation_milestones")
    initial = dict(version=1, started_at=(NOW - timedelta(days=1)).isoformat(),
                   lock_dev=info.st_dev, lock_ino=info.st_ino, history_proof_sha256="c" * 64)
    private(directory / "initial.json", initial)
    private(lock, dict(version=1, state="attempted", initial_sha256=hashlib.sha256(
        (directory / "initial.json").read_bytes()).hexdigest()))
    record = dict.fromkeys(READY_FIELDS)
    record.update({key: "c" * 64 for key in DIGEST_FIELDS})
    record.update(expected)
    record.update(initial)
    record.update(status="ready", mode="local_only", verified_at=NOW.isoformat(),
                  backup_finished_at=NOW.isoformat(), restore_verified_at=NOW.isoformat(),
                  retention_verified_at=NOW.isoformat(), resource_verified_at=NOW.isoformat(),
                  initial_receipt_sha256=hashlib.sha256((directory / "initial.json").read_bytes()).hexdigest(),
                  reason="verified")
    private(path, record)
    return path, record, expected


def test_ready_requires_exact_binding_initial_and_private_readonly_installation(state):
    path, record, expected = state
    with (pytest.raises(ActivationHold, match="mount_writable"),
          activation_fence(path, owner_uid=os.geteuid())):
        pass
    with activation_fence(path, owner_uid=os.geteuid(), readonly=False) as fence:
        assert fence.read_ready(expected=expected, now=NOW) == record
        with pytest.raises(ActivationHold, match="binding_mismatch"):
            fence.read_ready(expected={**expected, "db_oid": 124}, now=NOW)
        with pytest.raises(ActivationHold, match="exclusive_required"):
            fence.revoke()
        # A valid-looking ready file cannot replace the immutable initial.
        (path.parent / "initial.json").unlink()
        with pytest.raises(ActivationHold, match="file_untrusted"):
            fence.read_ready(expected=expected, now=NOW)
    assert not (path.parent / "initial.json").exists()


@pytest.mark.parametrize("key,value,reason", [
    ("version", True, "receipt_invalid"), ("db_oid", True, "binding_invalid"),
    ("status", "revoked", "not_ready"), ("mode", "live_safe", "not_ready"),
    ("reason", "manual_pass", "not_ready"), ("source_sha", "a", "binding_invalid"),
    ("roles_sha256", "", "digest_invalid"), ("unexpected", "secret", "receipt_invalid"),
    ("started_at", None, "timestamp_invalid"),
    ("verified_at", "2026-10-30T12:00:00Z", "timestamp_invalid"),
    ("backup_finished_at", "2026-10-28T10:00:00Z", "evidence_stale"),
    ("backup_finished_at", "2026-10-29T12:00:01Z", "evidence_stale"),
    ("retention_verified_at", "2026-10-28T10:00:00Z", "evidence_stale"),
    ("resource_verified_at", "2026-10-28T10:00:00Z", "evidence_stale"),
    ("restore_verified_at", "2026-09-29T11:59:59Z", "evidence_stale"),
    ("lock_ino", 0, "lock_changed"), ("initial_receipt_sha256", "e" * 64, "initial_mismatch"),
])
def test_unknown_malformed_future_stale_or_changed_evidence_never_opens(state, key, value, reason):
    path, record, expected = state
    record[key] = value
    private(path, record)
    with (activation_fence(path, owner_uid=os.geteuid(), readonly=False) as fence,
          pytest.raises(ActivationHold, match=reason)):
        fence.read_ready(expected=expected, now=NOW)


def test_restore_boundary_and_duplicate_json_keys(state):
    path, record, expected = state
    record["restore_verified_at"] = (NOW - timedelta(days=30)).isoformat()
    private(path, record)
    with activation_fence(path, owner_uid=os.geteuid(), readonly=False) as fence:
        assert fence.read_ready(expected=expected, now=NOW)["status"] == "ready"
        private(path, path.read_bytes()[:-1] + b',"status":"ready"}')
        with pytest.raises(ActivationHold, match="duplicate_key"):
            fence.read_ready(expected=expected, now=NOW)


@pytest.mark.parametrize("target", ["state.json", "initial.json", "activation.lock"])
@pytest.mark.parametrize("change", ["permissions", "hardlink", "symlink"])
def test_untrusted_files_never_open(state, target, change):
    path, _, expected = state
    victim = path.parent / target
    if change == "permissions":
        victim.chmod(0o644)
    elif change == "hardlink":
        os.link(victim, path.parent / "other")
    else:
        victim.rename(path.parent / "other")
        victim.symlink_to("other")
    with (pytest.raises((ActivationHold, OSError)),
          activation_fence(path, owner_uid=os.geteuid(), readonly=False) as fence):
        fence.read_ready(expected=expected, now=NOW)


def test_inode_and_directory_replacement_are_detected_while_held(state):
    path, _, expected = state
    with activation_fence(path, owner_uid=os.geteuid(), readonly=False) as fence:
        lock = path.parent / "activation.lock"
        lock.rename(path.parent / "retired.lock")
        private(lock, b"replacement")
        with pytest.raises(ActivationHold, match="lock_changed"):
            fence.read_ready(expected=expected, now=NOW)
    lock.unlink()
    (path.parent / "retired.lock").rename(lock)
    with activation_fence(path, owner_uid=os.geteuid(), readonly=False) as fence:
        path.parent.rename(path.parent.with_name("retired"))
        path.parent.mkdir(mode=0o700)
        with pytest.raises(ActivationHold, match="directory_changed"):
            fence.identity()


@pytest.mark.parametrize("failure_at", ["file", "directory"])
def test_exclusive_revoke_is_durable_and_keeps_initial_and_lock(state, monkeypatch, failure_at):
    path, record, expected = state
    initial = (path.parent / "initial.json").read_bytes()
    inode = (path.parent / "activation.lock").stat().st_ino
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        revoked = json.loads(path.read_bytes())
        assert set(revoked) == READY_FIELDS
        assert revoked["started_at"] == record["started_at"]
        assert revoked["status"] == "revoked"
        with pytest.raises(ActivationHold, match="not_ready"):
            fence.read_ready(expected=expected, now=NOW)
        private(path, record)
        fsync = os.fsync
        def failed(fd):
            is_directory = stat.S_ISDIR(os.fstat(fd).st_mode)
            if is_directory == (failure_at == "directory"):
                raise OSError("synthetic fsync failure")
            fsync(fd)
        monkeypatch.setattr(os, "fsync", failed)
        with pytest.raises(OSError, match="fsync"):
            fence.revoke()
        assert json.loads(path.read_bytes())["status"] == (
            "revoked" if failure_at == "directory" else "ready")
    assert (path.parent / "initial.json").read_bytes() == initial
    assert (path.parent / "activation.lock").stat().st_ino == inode
    assert not list(path.parent.glob(".revoke-*"))


def test_separate_processes_share_one_lock_with_bounded_refusal_and_release(state):
    path, _, _ = state
    code = """
import os,sys
from pathlib import Path
from twobrain_rec_server.product_analytics.activation_fence import activation_fence,ActivationHold
try:
    with activation_fence(Path(sys.argv[1]), owner_uid=os.geteuid(), exclusive=sys.argv[2]=='EX',
                          timeout=.05, readonly=False): print('locked')
except ActivationHold as e: print(str(e))
"""
    def child(mode):
        result = subprocess.run([sys.executable, "-c", code, str(path), mode],
                                capture_output=True, text=True, timeout=5, check=True)
        return result.stdout.strip()
    with activation_fence(path, owner_uid=os.geteuid(), readonly=False):
        assert child("SH") == "locked"
        assert child("EX") == "activation_lock_busy"
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True):
        assert child("SH") == child("EX") == "activation_lock_busy"
    assert child("EX") == "locked"


@pytest.mark.parametrize('marker', [b'', b'permanent', b'{', b'{"version":1,"state":"never_started"}',
                                    b'{"version":1,"state":"attempted","initial_sha256":"' + b'0' * 64 + b'"}'])
def test_ready_requires_attempt_marker_in_the_permanent_lock_inode(state, marker):
    path, record, expected = state
    private(path.parent / 'activation.lock', marker)
    # The inode remains the same: the permanent marker, not a second pathname,
    # must distinguish never-started from a lost/replaced initial receipt.
    with (activation_fence(path, owner_uid=os.geteuid(), readonly=False) as fence,
          pytest.raises(ActivationHold, match='initial_marker')):
        fence.read_ready(expected=expected, now=NOW)


def test_missing_initial_after_attempt_cannot_be_recreated_with_a_new_t0(state):
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, record, _ = state
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        (path.parent / 'initial.json').unlink()
        before = (path.parent / 'activation.lock').read_bytes()
        with pytest.raises(ActivationHold, match='initial_already_attempted'):
            operator._create_initial(fence, started_at=NOW, history_proof_sha256='d' * 64)
        assert (path.parent / 'activation.lock').read_bytes() == before
        assert not (path.parent / 'initial.json').exists()


def test_one_time_initial_preserves_lock_inode_and_refuses_repeat(state):
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, _ = state
    (path.parent / 'initial.json').unlink()
    private(path.parent / 'activation.lock', {'version': 1, 'state': 'never_started'})
    info = (path.parent / 'activation.lock').stat()
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        raw = operator._create_initial(fence, started_at=NOW, history_proof_sha256='d' * 64)
        assert raw == (path.parent / 'initial.json').read_bytes()
        assert json.loads(raw)['started_at'] == NOW.isoformat()
        assert json.loads((path.parent / 'activation.lock').read_bytes()) == {
            'version': 1, 'state': 'attempted', 'initial_sha256': hashlib.sha256(raw).hexdigest(),
        }
        assert (path.parent / 'activation.lock').stat().st_ino == info.st_ino
        with pytest.raises(ActivationHold, match='initial_already_attempted'):
            operator._create_initial(fence, started_at=NOW + timedelta(seconds=1), history_proof_sha256='e' * 64)


@pytest.mark.parametrize('failure_at', ['marker', 'initial', 'directory'])
def test_uncertain_initial_write_never_restores_never_started_marker(state, monkeypatch, failure_at):
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, _ = state
    (path.parent / 'initial.json').unlink()
    private(path.parent / 'activation.lock', {'version': 1, 'state': 'never_started'})
    lock_ino = (path.parent / 'activation.lock').stat().st_ino
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        fsync = os.fsync
        def fail(fd):
            info = os.fstat(fd)
            kind = ('directory' if stat.S_ISDIR(info.st_mode) else 'marker' if info.st_ino == lock_ino else 'initial')
            if kind == failure_at:
                raise OSError('synthetic fsync failure')
            fsync(fd)
        monkeypatch.setattr(os, 'fsync', fail)
        with pytest.raises(OSError, match='fsync failure'):
            operator._create_initial(fence, started_at=NOW, history_proof_sha256='d' * 64)
        monkeypatch.setattr(os, 'fsync', fsync)
        assert json.loads((path.parent / 'activation.lock').read_bytes())['state'] == 'attempted'
        with pytest.raises(ActivationHold, match='initial_already_attempted'):
            operator._create_initial(fence, started_at=NOW + timedelta(seconds=1), history_proof_sha256='e' * 64)


# --- Final ready writer: internal step after the full stopped verifier -----------------


def _evidence(now=NOW):
    return {
        **{key: "d" * 64 for key in (
            "ledger_invariants_sha256", "roles_sha256", "backup_manifest_sha256",
            "restore_receipt_sha256", "disposition_coverage_sha256",
            "retention_receipt_sha256", "resource_guard_sha256")},
        "backup_finished_at": now - timedelta(hours=1),
        "restore_verified_at": now - timedelta(days=2),
        "retention_verified_at": now - timedelta(minutes=5),
        "resource_verified_at": now - timedelta(minutes=1),
    }


def test_ready_writer_publishes_one_record_the_application_reader_accepts(state):
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    initial = (path.parent / "initial.json").read_bytes()
    marker = (path.parent / "activation.lock").read_bytes()
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        raw = operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)
        record = json.loads(raw)
        assert path.read_bytes() == raw and stat.S_IMODE(path.stat().st_mode) == 0o600
        assert set(record) == READY_FIELDS and record["status"] == "ready"
        assert record["mode"] == "local_only" and record["reason"] == "verified"
        assert record["verified_at"] == NOW.isoformat()
        assert record["backup_finished_at"] == (NOW - timedelta(hours=1)).isoformat()
        # Period start, proof and lock identity come only from the permanent initial receipt.
        original = json.loads(initial)
        assert all(record[key] == original[key] for key in original)
        assert record["initial_receipt_sha256"] == hashlib.sha256(initial).hexdigest()
        assert fence.read_ready(expected=expected, now=NOW) == record
        # A mismatching expectation of the application still never opens.
        with pytest.raises(ActivationHold, match="binding_mismatch"):
            fence.read_ready(expected={**expected, "db_oid": 124}, now=NOW)
    assert (path.parent / "initial.json").read_bytes() == initial
    assert (path.parent / "activation.lock").read_bytes() == marker
    assert not list(path.parent.glob(".ready-*")) and not list(path.parent.glob(".revoke-*"))


def test_ready_writer_needs_exclusive_fence_and_a_durable_revoke_first(state):
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    with (activation_fence(path, owner_uid=os.geteuid(), readonly=False) as fence,
          pytest.raises(ActivationHold, match="exclusive_required")):
        operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)
    before = path.read_bytes()
    # A ready file that was never revoked cannot be silently replaced.
    with (activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence,
          pytest.raises(ActivationHold, match="operator_not_revoked")):
        operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)
    assert path.read_bytes() == before


@pytest.mark.parametrize("change", [
    "missing", "extra", "short_digest", "upper_digest", "naive_time", "future_time",
    "stale_backup", "stale_retention", "stale_resource", "stale_restore", "bad_binding",
    "bad_binding_format", "extra_binding_key",
])
def test_ready_writer_refuses_malformed_or_stale_evidence_without_publishing(state, change, monkeypatch):
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    evidence = _evidence()
    binding = dict(expected)
    if change == "missing":
        del evidence["roles_sha256"]
    elif change == "extra":
        evidence["unexpected"] = "secret"
    elif change == "short_digest":
        evidence["roles_sha256"] = "d" * 63
    elif change == "upper_digest":
        evidence["roles_sha256"] = "D" * 64
    elif change == "naive_time":
        evidence["backup_finished_at"] = NOW.replace(tzinfo=None)
    elif change == "future_time":
        evidence["resource_verified_at"] = NOW + timedelta(seconds=1)
    elif change == "stale_backup":
        evidence["backup_finished_at"] = NOW - timedelta(hours=26)
    elif change == "stale_retention":
        evidence["retention_verified_at"] = NOW - timedelta(hours=26, seconds=1)
    elif change == "stale_resource":
        evidence["resource_verified_at"] = NOW - timedelta(hours=27)
    elif change == "stale_restore":
        evidence["restore_verified_at"] = NOW - timedelta(days=30, seconds=1)
    elif change == "bad_binding":
        binding["db_oid"] = True
    elif change == "bad_binding_format":
        binding["source_sha"] = "a"
    else:
        binding["extra"] = 1
    replaced = []
    real_replace = os.replace
    monkeypatch.setattr(os, "replace", lambda *a, **kw: (replaced.append(a), real_replace(*a, **kw))[1])
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        replaced.clear()
        revoked = path.read_bytes()
        with pytest.raises(ActivationHold):
            operator._write_ready(fence, binding=binding, evidence=evidence, now=NOW)
        assert path.read_bytes() == revoked
        # Refused before anything was published: no replace of the state file at all.
        assert replaced == []
        assert json.loads(revoked)["status"] == "revoked"
    assert not list(path.parent.glob(".ready-*"))


def test_ready_writer_accepts_restore_exactly_at_the_thirty_day_boundary(state):
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    evidence = _evidence()
    evidence["restore_verified_at"] = NOW - timedelta(days=30)
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        record = json.loads(operator._write_ready(fence, binding=expected, evidence=evidence, now=NOW))
        assert record["status"] == "ready"


@pytest.mark.parametrize("damage", ["marker_never_started", "marker_other_digest", "initial_missing", "initial_lock"])
def test_ready_writer_never_publishes_without_the_exact_permanent_initial(state, damage):
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        revoked = path.read_bytes()
        if damage == "marker_never_started":
            private(path.parent / "activation.lock", {"version": 1, "state": "never_started"})
        elif damage == "marker_other_digest":
            private(path.parent / "activation.lock",
                    {"version": 1, "state": "attempted", "initial_sha256": "0" * 64})
        elif damage == "initial_missing":
            (path.parent / "initial.json").unlink()
        else:
            initial = json.loads((path.parent / "initial.json").read_bytes())
            initial["lock_ino"] += 1
            private(path.parent / "initial.json", initial)
            private(path.parent / "activation.lock", dict(
                version=1, state="attempted",
                initial_sha256=hashlib.sha256((path.parent / "initial.json").read_bytes()).hexdigest()))
        with pytest.raises(ActivationHold):
            operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)
        assert path.read_bytes() == revoked


@pytest.mark.parametrize("failure_at", ["file", "directory"])
def test_ready_writer_fsync_failure_leaves_admission_revoked(state, monkeypatch, failure_at):
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        fsync = os.fsync

        def failed(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode) == (failure_at == "directory"):
                raise OSError("synthetic fsync failure")
            fsync(fd)

        monkeypatch.setattr(os, "fsync", failed)
        with pytest.raises(OSError, match="fsync"):
            operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)
        monkeypatch.setattr(os, "fsync", fsync)
        # A failed publication never leaves an open record behind.
        with pytest.raises(ActivationHold, match="not_ready"):
            fence.read_ready(expected=expected, now=NOW)
    assert not list(path.parent.glob(".ready-*"))


def test_ready_writer_revokes_when_the_readback_cannot_prove_the_binding(state, monkeypatch):
    from twobrain_rec_server.product_analytics import activation_fence as fence_module
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        real = fence_module.ActivationFence.read_ready

        def refuse(self, *, expected, now=None):
            raise ActivationHold("activation_binding_mismatch")

        monkeypatch.setattr(fence_module.ActivationFence, "read_ready", refuse)
        with pytest.raises(ActivationHold, match="binding_mismatch"):
            operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)
        monkeypatch.setattr(fence_module.ActivationFence, "read_ready", real)
        assert json.loads(path.read_bytes())["status"] == "revoked"
        with pytest.raises(ActivationHold, match="not_ready"):
            fence.read_ready(expected=expected, now=NOW)


def test_ready_writer_still_reads_back_when_temporary_name_cleanup_fails(state, monkeypatch):
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        real = os.unlink

        def broken(name, *args, **kwargs):
            if str(name).startswith(".ready-"):
                raise PermissionError("synthetic unlink failure")
            return real(name, *args, **kwargs)

        monkeypatch.setattr(os, "unlink", broken)
        # The temporary name is already gone after replace; cleanup errors never skip the readback.
        raw = operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)
        assert json.loads(raw)["status"] == "ready"


@pytest.mark.parametrize("revoke_fails", [False, True])
def test_ready_writer_closes_admission_even_when_the_revoke_cannot_run(state, monkeypatch, revoke_fails):
    from twobrain_rec_server.product_analytics import activation_fence as fence_module
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        fsync = os.fsync
        directory_syncs = 0

        def failed(fd):
            nonlocal directory_syncs
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                directory_syncs += 1
                # The first directory sync is the precondition; fail the one after replace.
                if directory_syncs == 2:
                    raise OSError("synthetic fsync failure")
            fsync(fd)

        monkeypatch.setattr(os, "fsync", failed)
        if revoke_fails:
            def no_revoke(self):
                raise OSError("synthetic revoke failure")

            monkeypatch.setattr(fence_module.ActivationFence, "revoke", no_revoke)
        with pytest.raises(OSError, match="fsync"):
            operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)
        monkeypatch.setattr(os, "fsync", fsync)
        # Either a durable tombstone or a missing file: both are closed states.
        with pytest.raises(ActivationHold, match="not_ready|file_untrusted"):
            fence.read_ready(expected=expected, now=NOW)


def test_ready_writer_reports_possible_open_admission_when_nothing_can_close_it(state, monkeypatch):
    from twobrain_rec_server.product_analytics import activation_fence as fence_module
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()

        def no_revoke(self):
            raise OSError("synthetic revoke failure")

        real_unlink = os.unlink

        def no_unlink(name, *args, **kwargs):
            if name == fence.state_name:
                raise OSError("synthetic unlink failure")
            return real_unlink(name, *args, **kwargs)

        fsync = os.fsync
        syncs = 0

        def failed(fd):
            nonlocal syncs
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                syncs += 1
                if syncs == 2:
                    raise OSError("synthetic fsync failure")
            fsync(fd)

        monkeypatch.setattr(fence_module.ActivationFence, "revoke", no_revoke)
        monkeypatch.setattr(os, "unlink", no_unlink)
        monkeypatch.setattr(os, "fsync", failed)
        with pytest.raises(ActivationHold, match="may_be_open"):
            operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)


@pytest.mark.parametrize("where", ["readback", "directory_sync", "replace"])
def test_ready_writer_closes_admission_when_interrupted_after_publication(state, monkeypatch, where):
    from twobrain_rec_server.product_analytics import activation_fence as fence_module
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        if where == "readback":
            def interrupted(self, **kwargs):
                raise KeyboardInterrupt

            monkeypatch.setattr(fence_module.ActivationFence, "read_ready", interrupted)
        elif where == "directory_sync":
            fsync = os.fsync
            syncs = 0

            def interrupted(fd):
                nonlocal syncs
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    syncs += 1
                    if syncs == 2:
                        raise KeyboardInterrupt
                fsync(fd)

            monkeypatch.setattr(os, "fsync", interrupted)
        else:
            def interrupted(*args, **kwargs):
                raise KeyboardInterrupt

            monkeypatch.setattr(os, "replace", interrupted)
        with pytest.raises(KeyboardInterrupt):
            operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)
        monkeypatch.undo()
        with pytest.raises(ActivationHold, match="not_ready|file_untrusted"):
            fence.read_ready(expected=expected, now=NOW)


def test_ready_writer_finishes_the_withdrawal_when_a_second_interrupt_arrives(state, monkeypatch):
    from twobrain_rec_server.product_analytics import activation_fence as fence_module
    from twobrain_rec_server.product_analytics import activation_operator as operator

    path, _, expected = state
    with activation_fence(path, owner_uid=os.geteuid(), exclusive=True) as fence:
        fence.revoke()
        real_revoke = fence_module.ActivationFence.revoke
        calls = 0

        def twice_interrupted(self):
            nonlocal calls
            calls += 1
            if calls == 1:
                # Already-revoked fences skip the precondition revoke, so this is the withdrawal.
                raise KeyboardInterrupt
            return real_revoke(self)

        def first(self, **kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr(fence_module.ActivationFence, "revoke", twice_interrupted)
        monkeypatch.setattr(fence_module.ActivationFence, "read_ready", first)
        with pytest.raises(KeyboardInterrupt):
            operator._write_ready(fence, binding=expected, evidence=_evidence(), now=NOW)
        assert calls == 2  # the interrupted revoke was retried to completion
        monkeypatch.undo()
        with pytest.raises(ActivationHold, match="not_ready|file_untrusted"):
            fence.read_ready(expected=expected, now=NOW)
