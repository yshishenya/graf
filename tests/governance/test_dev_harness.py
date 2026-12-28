from __future__ import annotations

import importlib.util
import json
import multiprocessing
from pathlib import Path
import os

import pytest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("dev_harness", ROOT / "scripts" / "dev-harness.py")
assert SPEC and SPEC.loader
dev_harness = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dev_harness)
CONTRACTS_SPEC = importlib.util.spec_from_file_location(
    "dev_harness_ci_contracts", ROOT / "harness/src/dev_harness/ci_contracts.py"
)
assert CONTRACTS_SPEC and CONTRACTS_SPEC.loader
ci_contracts = importlib.util.module_from_spec(CONTRACTS_SPEC)
CONTRACTS_SPEC.loader.exec_module(ci_contracts)


def run(operation, root, **kwargs):
    old = os.environ.get("GRAF_DEV_STATE_DIR")
    os.environ["GRAF_DEV_STATE_DIR"] = str(root)
    try:
        return getattr(dev_harness, f"operation_{operation}")(type("Args", (), kwargs)())
    finally:
        if old is None:
            os.environ.pop("GRAF_DEV_STATE_DIR", None)
        else:
            os.environ["GRAF_DEV_STATE_DIR"] = old


def build(root, sha, feature="216"):
    return run("build", root, sha=sha, feature_id=feature, operator="test", migration_head="dev-head", dry_run=False)["manifest"]


def test_build_promote_status_smoke_and_rollback(tmp_path):
    sha_a = "a" * 40
    sha_b = "b" * 40
    first = build(tmp_path, sha_a)
    run("promote", tmp_path, manifest=str(tmp_path / "manifests" / f"{first['manifest_id']}.json"), dry_run=False)
    assert run("status", tmp_path)["manifest"]["source_sha"] == sha_a
    assert run("smoke", tmp_path, fixture=True)["status"] == "pass"
    second = build(tmp_path, sha_b)
    run("promote", tmp_path, manifest=str(tmp_path / "manifests" / f"{second['manifest_id']}.json"), dry_run=False)
    assert run("rollback", tmp_path, manifest_id=None, dry_run=False)["manifest"]["source_sha"] == sha_a


def test_portable_event_identity_resolves_nested_merge_group() -> None:
    result = ci_contracts.resolve_event_identity(
        {"merge_group": {"head_sha": "a" * 40, "base_sha": "b" * 40,
                          "id": "mg-1", "pull_requests": [{"number": 7}]}},
        "merge_group",
    )
    assert result["target_sha"] == "a" * 40
    assert result["pull_request_numbers"] == [7]


def test_portable_event_identity_defers_real_merge_group_mapping() -> None:
    result = ci_contracts.resolve_event_identity(
        {"merge_group": {"head_sha": "a" * 40, "base_sha": "b" * 40}},
        "merge_group",
    )
    assert result["merge_group_id"] == "head-" + "a" * 40
    assert result["pull_request_numbers"] == []


def test_portable_receipt_validator_rejects_stale_success() -> None:
    sha = "a" * 40
    receipt = {
        "schema_version": 1, "status": "passed", "event_name": "pull_request",
        "workflow": "governance", "run_id": "run-1", "run_attempt": 1,
        "workflow_url": "https://github.com/example/project/actions/runs/1",
        "target_sha": sha, "base_sha": "b" * 40, "pull_request_numbers": [1],
        "merge_group_id": None, "requested_sha": sha, "observed_sha_start": sha,
        "observed_sha_end": "c" * 40, "final_cleanliness": "pass",
        "local_evidence_digest": "sha256:" + "d" * 64,
        "started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:01:00Z",
    }
    assert ci_contracts.ci_receipt(receipt)


def test_portable_receipt_matches_canonical_fail_closed_contract() -> None:
    sha = "a" * 40
    good = {
        "schema_version": 1, "status": "passed", "event_name": "pull_request",
        "workflow": "governance", "run_id": "run-1", "run_attempt": 1,
        "workflow_url": "https://github.com/example/project/actions/runs/1",
        "target_sha": sha, "base_sha": "b" * 40, "pull_request_numbers": [1],
        "merge_group_id": None, "requested_sha": sha, "observed_sha_start": sha,
        "observed_sha_end": sha, "final_cleanliness": "pass",
        "local_evidence_digest": "sha256:" + "c" * 64,
        "started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:01:00Z",
    }
    assert ci_contracts.ci_receipt(good) == []
    assert ci_contracts.ci_receipt({**good, "raw_transcript": "private"})
    assert ci_contracts.ci_receipt({**good, "workflow_url": "http://example.test"})
    assert ci_contracts.ci_receipt({**good, "local_evidence_digest": "bad"})
    assert ci_contracts.ci_receipt({**good, "merge_group_id": "mg/1"})
    assert ci_contracts.ci_receipt({**good, "conclusion": "failed"})
    assert ci_contracts.ci_receipt({**good, "observed_sha_end": "d" * 40})


def test_live_rollback_publishes_pointer_only_after_verified_adapter(monkeypatch, tmp_path):
    first = build(tmp_path, "a" * 40)
    run("promote", tmp_path, manifest=str(tmp_path / "manifests" / f"{first['manifest_id']}.json"), dry_run=False)
    second = build(tmp_path, "b" * 40)
    run("promote", tmp_path, manifest=str(tmp_path / "manifests" / f"{second['manifest_id']}.json"), dry_run=False)
    before = json.loads((tmp_path / "active-manifest.json").read_text(encoding="utf-8"))
    calls = []

    class FakeAdapter:
        def __init__(self, _root, _state):
            pass

        def rollback(self, active, target):
            calls.append((active["source_sha"], target["source_sha"]))
            return {"mode": "live", "checks": {"backend_health": "pass"}}

    monkeypatch.setattr(dev_harness, "GrafLocalAdapter", FakeAdapter)
    monkeypatch.setattr(dev_harness, "state_dir", lambda **_: tmp_path)
    result = run("rollback", tmp_path, manifest_id=None, dry_run=False, live=True)

    after = json.loads((tmp_path / "active-manifest.json").read_text(encoding="utf-8"))
    assert calls == [("b" * 40, "a" * 40)]
    assert before["manifest_id"] != after["manifest_id"]
    assert after["manifest_id"] == first["manifest_id"]
    assert result["adapter"]["checks"]["backend_health"] == "pass"
    restored = json.loads((tmp_path / "manifests" / f"{first['manifest_id']}.json").read_text(encoding="utf-8"))
    assert restored["health"]["result"] == "pass"


def test_build_same_active_sha_is_idempotent_and_preserves_active_record(tmp_path):
    sha = "a" * 40
    first = build(tmp_path, sha)
    run("promote", tmp_path, manifest=str(tmp_path / "manifests" / f"{first['manifest_id']}.json"), dry_run=False)
    rebuilt = run("build", tmp_path, sha=sha, feature_id="216", operator="test", migration_head="dev-head", dry_run=False)
    assert rebuilt["idempotent"] is True
    assert rebuilt["manifest"]["status"] == "active"
    assert run("status", tmp_path)["manifest"]["status"] == "active"


def test_repromote_active_manifest_recovers_stopped_runtime_without_self_parent(tmp_path, monkeypatch):
    first = build(tmp_path, "a" * 40)
    path = tmp_path / "manifests" / f"{first['manifest_id']}.json"
    run("promote", tmp_path, manifest=str(path), dry_run=False)
    assert run("promote", tmp_path, manifest=str(path), dry_run=False)["idempotent"]
    monkeypatch.setattr(dev_harness, "state_dir", lambda **_: tmp_path)
    monkeypatch.setattr(dev_harness.GrafLocalAdapter, "_runtime_is_live", lambda *a: False)
    calls = []
    def restart(self, manifest, **kwargs):
        calls.append(manifest["source_sha"])
        return {"mode": "live", "checks": {"backend_health": "pass"}}
    monkeypatch.setattr(dev_harness.GrafLocalAdapter, "promote", restart)
    result = run("promote", tmp_path, manifest=str(path), dry_run=False, live=True)
    assert calls == ["a" * 40]
    assert result["manifest"]["parent_manifest_id"] is None
    altered = dict(result["manifest"], operator="changed")
    alternate = tmp_path / "altered.json"
    alternate.write_text(json.dumps(altered))
    with pytest.raises(dev_harness.HarnessError, match="active manifest identity"):
        run("promote", tmp_path, manifest=str(alternate), dry_run=False, live=True)
    assert calls == ["a" * 40]


def test_build_requires_or_resolves_feature_identity(tmp_path, tmp_path_factory, monkeypatch):
    machine = tmp_path_factory.mktemp("graf-dev-machine")
    monkeypatch.setattr(dev_harness, "_machine_state_base", lambda: machine)
    monkeypatch.delenv("GRAF_FEATURE_ID", raising=False)
    monkeypatch.setattr(dev_harness, "_repo_root", lambda: tmp_path / "repo")
    with pytest.raises(dev_harness.HarnessError, match="feature id is required"):
        run("build", tmp_path, sha="a" * 40, feature_id=None, operator="test", migration_head="dev-head", dry_run=True)
    pointer = tmp_path / "repo" / ".specify"
    pointer.mkdir(parents=True)
    (pointer / "feature.json").write_text(json.dumps({"feature_id": "216"}), encoding="utf-8")
    result = run("build", tmp_path, sha="a" * 40, feature_id=None, operator="test", migration_head="dev-head", dry_run=True)
    assert result["manifest"]["feature_id"] == "216"


def test_build_resolves_migration_head_for_real_checkout(tmp_path, tmp_path_factory, monkeypatch):
    machine = tmp_path_factory.mktemp("graf-dev-machine")
    monkeypatch.setattr(dev_harness, "_machine_state_base", lambda: machine)
    repo = tmp_path / "repo"
    (repo / "apps" / "server").mkdir(parents=True)
    (repo / "apps" / "server" / "alembic.ini").write_text("[alembic]\n", encoding="utf-8")
    monkeypatch.setattr(dev_harness, "_repo_root", lambda: repo)
    calls = []

    def fake_run(command, *, cwd, env=None):
        calls.append((command, cwd))
        return "0085_merge_summary_mediascribe (head)"

    monkeypatch.setattr(dev_harness, "_run_command", fake_run)
    result = run(
        "build",
        tmp_path / "state",
        sha="a" * 40,
        feature_id="216",
        operator="test",
        migration_head="unknown",
        dry_run=True,
    )

    assert result["manifest"]["migration_head"] == "0085_merge_summary_mediascribe"
    assert calls == [(["uv", "run", "alembic", "heads"], repo / "apps" / "server")]


def test_dry_run_does_not_activate_and_reset_requires_confirmation(tmp_path):
    manifest = build(tmp_path, "c" * 40)
    candidate = tmp_path / "manifests" / f"{manifest['manifest_id']}.json"
    run("promote", tmp_path, manifest=str(candidate), dry_run=True)
    assert not (tmp_path / "active-manifest.json").exists()
    with pytest.raises(dev_harness.HarnessError):
        run("reset_data", tmp_path, confirm_dev_reset=False, dry_run=False)


def test_mismatched_component_and_production_boundary_are_rejected(tmp_path):
    manifest = build(tmp_path, "d" * 40)
    manifest["components"]["frontend"]["source_sha"] = "e" * 40
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(dev_harness.HarnessError, match="frontend"):
        run("promote", tmp_path, manifest=str(bad), dry_run=False)
    os.environ["GRAF_DEV_STATE_DIR"] = str(tmp_path / "production-data")
    try:
        with pytest.raises(dev_harness.HarnessError, match="production"):
            dev_harness.state_dir()
    finally:
        os.environ.pop("GRAF_DEV_STATE_DIR", None)


def test_app_snapshot_preserves_bundle_symlinks(monkeypatch, tmp_path):
    adapter = dev_harness.GrafLocalAdapter(tmp_path, tmp_path)
    production = tmp_path / "GRAF.app"
    monkeypatch.setattr(dev_harness, "PRODUCTION_APP_PATH", production)
    destination = tmp_path / "GRAF Dev.app"
    contents = destination / "Contents"
    contents.mkdir(parents=True)
    target = contents / "Versions" / "A"
    target.mkdir(parents=True)
    link = contents / "Current"
    link.symlink_to("Versions/A", target_is_directory=True)
    monkeypatch.setenv("GRAF_DEV_INSTALL_PATH", str(destination))

    backup = adapter._snapshot_app()

    assert backup is not None
    assert (backup / "Contents/Current").is_symlink()
    assert (backup / "Contents/Current").readlink() == Path("Versions/A")


def test_app_restore_keeps_installed_path_during_atomic_swap(monkeypatch, tmp_path):
    adapter = dev_harness.GrafLocalAdapter(tmp_path, tmp_path)
    destination = tmp_path / "GRAF Dev.app"
    backup = tmp_path / "previous.app"
    (destination / "Contents").mkdir(parents=True)
    (backup / "Contents").mkdir(parents=True)
    (destination / "Contents/marker").write_text("candidate", encoding="utf-8")
    (backup / "Contents/marker").write_text("previous", encoding="utf-8")
    monkeypatch.setenv("GRAF_DEV_INSTALL_PATH", str(destination))
    monkeypatch.setattr(adapter, "_terminate_dev_app", lambda _: None)
    monkeypatch.setattr(adapter, "_refresh_dev_app_registration", lambda _: None)
    observed = []

    def swap(staged, installed):
        observed.append(installed.exists())
        candidate = tmp_path / "candidate-after-swap.app"
        installed.replace(candidate)
        staged.replace(installed)
        candidate.replace(staged)

    monkeypatch.setattr(adapter, "_atomic_swap_dev_app", swap)
    adapter._restore_app(backup)

    assert observed == [True]
    assert destination.is_dir()
    assert (destination / "Contents/marker").read_text(encoding="utf-8") == "previous"
    assert (backup / "Contents/marker").read_text(encoding="utf-8") == "previous"


def test_app_restore_discards_failed_first_install(monkeypatch, tmp_path):
    adapter = dev_harness.GrafLocalAdapter(tmp_path, tmp_path)
    destination = tmp_path / "GRAF Dev.app"
    (destination / "Contents").mkdir(parents=True)
    monkeypatch.setenv("GRAF_DEV_INSTALL_PATH", str(destination))
    monkeypatch.setattr(adapter, "_terminate_dev_app", lambda _: None)

    adapter._restore_app(None)

    assert not destination.exists()
    assert not list(tmp_path.glob(".GRAF Dev.app.discard.*"))


def test_app_restore_cleans_partial_snapshot_copy(monkeypatch, tmp_path):
    adapter = dev_harness.GrafLocalAdapter(tmp_path, tmp_path)
    destination = tmp_path / "GRAF Dev.app"
    backup = tmp_path / "previous.app"
    (destination / "Contents").mkdir(parents=True)
    (backup / "Contents").mkdir(parents=True)
    monkeypatch.setenv("GRAF_DEV_INSTALL_PATH", str(destination))
    monkeypatch.setattr(adapter, "_terminate_dev_app", lambda _: None)

    def partial_copy(_source, target, *, symlinks):
        Path(target).mkdir(parents=True)
        raise OSError("injected snapshot copy failure")

    monkeypatch.setattr(dev_harness.shutil, "copytree", partial_copy)
    with pytest.raises(OSError, match="injected snapshot copy failure"):
        adapter._restore_app(backup)

    assert destination.is_dir()
    assert backup.is_dir()
    assert not list(tmp_path.glob(".GRAF Dev.app.restore.*"))


def test_status_reports_missing_installed_app(monkeypatch, tmp_path):
    """A lost installation must be visible in status, not only at the next promote."""
    destination = tmp_path / "GRAF Dev.app"
    monkeypatch.setenv("GRAF_DEV_INSTALL_PATH", str(destination))
    manifest = build(tmp_path, "c" * 40)
    run(
        "promote",
        tmp_path,
        manifest=str(tmp_path / "manifests" / f"{manifest['manifest_id']}.json"),
        dry_run=False,
    )

    missing = run("status", tmp_path)

    assert missing["app"] == {"path": str(destination), "installed": False}
    assert len(missing["warnings"]) == 1
    assert "missing" in missing["warnings"][0]
    assert str(destination) in missing["warnings"][0]

    destination.mkdir()

    present = run("status", tmp_path)

    assert present["app"] == {"path": str(destination), "installed": True}
    assert "warnings" not in present


def test_dev_app_destination_honours_the_injected_path(monkeypatch, tmp_path):
    """Every lifecycle site, including schema transitions, resolves one path."""
    injected = tmp_path / "GRAF Dev.app"
    monkeypatch.setenv("GRAF_DEV_INSTALL_PATH", str(injected))
    assert dev_harness._dev_app_destination() == injected

    monkeypatch.setenv("GRAF_DEV_INSTALL_PATH", "")
    assert dev_harness._dev_app_destination() == dev_harness.DEV_APP_PATH

    monkeypatch.setenv("GRAF_DEV_INSTALL_PATH", str(tmp_path / "wrong-name"))
    with pytest.raises(dev_harness.HarnessError, match="GRAF Dev.app"):
        dev_harness._installed_app_state()

    monkeypatch.setenv("GRAF_DEV_INSTALL_PATH", "GRAF Dev.app")
    with pytest.raises(dev_harness.HarnessError, match="absolute"):
        dev_harness._installed_app_state()

    monkeypatch.delenv("GRAF_DEV_INSTALL_PATH")
    assert dev_harness._dev_app_destination() == dev_harness.DEV_APP_PATH


def test_status_reports_app_state_for_blocked_and_recovery_outcomes(monkeypatch, tmp_path):
    monkeypatch.setenv("GRAF_DEV_INSTALL_PATH", str(tmp_path / "GRAF Dev.app"))

    blocked = run("status", tmp_path)
    assert blocked["status"] == "blocked"
    assert blocked["app"] == {"path": str(tmp_path / "GRAF Dev.app"), "installed": False}
    assert blocked["warnings"] == [
        f"installed Dev app is missing at {tmp_path / 'GRAF Dev.app'}; no active manifest is available"
    ]

    monkeypatch.setattr(
        dev_harness,
        "_read_schema_transition",
        lambda _root: {"phase": "migrating", "target": {"source_sha": "e" * 40}},
    )
    transition = run("status", tmp_path)
    assert transition["status"] == "rollback_required"
    assert transition["app"] == blocked["app"]
    assert transition["warnings"] == [
        f"installed Dev app is missing at {tmp_path / 'GRAF Dev.app'}; recover the unfinished schema transition before manual checks"
    ]
    monkeypatch.setattr(dev_harness, "_read_schema_transition", lambda _root: None)

    recovery = {
        "schema_version": "dev-rollback-required.v1",
        "status": "rollback_required",
        "manifest_id": "dev-" + "d" * 12,
        "source_sha": "d" * 40,
    }
    manifest = build(tmp_path, "d" * 40)
    recovery["manifest_id"] = manifest["manifest_id"]
    dev_harness._write_json(tmp_path / "manifests" / f"{manifest['manifest_id']}.json", manifest)
    dev_harness._write_json(tmp_path / "rollback-required.json", recovery)

    required = run("status", tmp_path)
    assert required["status"] == "rollback_required"
    assert required["app"] == blocked["app"]
    assert required["warnings"] == [
        f"installed Dev app is missing at {tmp_path / 'GRAF Dev.app'}; restore it from the rollback-required manifest before manual checks"
    ]


def _promote_worker(root: str, manifest: str, queue) -> None:
    try:
        result = run("promote", Path(root), manifest=manifest, dry_run=False)
        queue.put(("pass", result["manifest"]["manifest_id"]))
    except Exception as exc:  # pragma: no cover - exercised by process race.
        queue.put(("fail", str(exc)))


def test_concurrent_promote_is_serialized(tmp_path):
    parent = build(tmp_path, "a" * 40)
    parent_path = tmp_path / "manifests" / f"{parent['manifest_id']}.json"
    run("promote", tmp_path, manifest=str(parent_path), dry_run=False)
    candidates = [build(tmp_path, sha * 40) for sha in ("e", "f")]
    assert all(candidate["parent_manifest_id"] == parent["manifest_id"] for candidate in candidates)
    queue = multiprocessing.Queue()
    processes = [multiprocessing.Process(
        target=_promote_worker,
        args=(str(tmp_path), str(tmp_path / "manifests" / f"{candidate['manifest_id']}.json"), queue),
    ) for candidate in candidates]
    for process in processes:
        process.start()
    for process in processes:
        process.join(10)
    outcomes = [queue.get(timeout=2) for _ in processes]
    assert all(process.exitcode == 0 for process in processes)
    # Distinct candidates compete for one parent; rereading a shared manifest
    # after publication would instead be a valid idempotent promote.
    winners = [value for status, value in outcomes if status == "pass"]
    failures = [value for status, value in outcomes if status == "fail"]
    assert len(winners) == 1
    assert failures == ["candidate parent manifest is stale; rebuild from current active Dev manifest"]
    winner = next(candidate for candidate in candidates if candidate["manifest_id"] == winners[0])
    active = run("status", tmp_path)["manifest"]
    assert active["manifest_id"] == winner["manifest_id"]
    assert active["source_sha"] == winner["source_sha"]
    assert active["parent_manifest_id"] == parent["manifest_id"]


def test_signed_app_identity_ignores_paths_and_plist_order_but_detects_changes(monkeypatch, tmp_path):
    import plistlib

    app = dev_harness.GrafLocalAdapter(ROOT, tmp_path)
    values = {"com.apple.security.device.audio-input": True, "test": False}

    def command(argv, **_kwargs):
        if "--entitlements" in argv:
            # A change of key order must not change the measured identity.
            content = dict(reversed(list(values.items()))) if "second" in argv[-1] else values
            stdout = plistlib.dumps(content, sort_keys=False).decode()
            stderr = f"Executable={argv[-1]}/Contents/MacOS/GRAF"
        elif "-dr" in argv:
            stdout, stderr = "", 'designated => identifier "pro.2brain.graf.dev"'
        else:
            stdout, stderr = "", "Authority=GRAF Local Code Signing"
        if _kwargs.get("stderr") == dev_harness.subprocess.STDOUT:
            stdout += "\n" + stderr
        return dev_harness.subprocess.CompletedProcess(argv, 0, stdout, stderr)

    monkeypatch.setattr(dev_harness.subprocess, "run", command)
    first = app._measure_signed_app_identity(tmp_path / "first.app")
    assert first == app._measure_signed_app_identity(tmp_path / "second.app")
    values["com.apple.security.device.audio-input"] = False
    assert first[2] != app._measure_signed_app_identity(tmp_path / "second.app")[2]
    monkeypatch.setattr(dev_harness, "_run_command", lambda *_args, **_kwargs: "<plist>broken")
    with pytest.raises(dev_harness.HarnessError, match="no readable entitlements"):
        app._measure_signed_app_identity(tmp_path / "invalid.app")


def test_live_publication_failure_requires_recovery(monkeypatch, tmp_path):
    item = build(tmp_path, "e" * 40)
    original = dev_harness._write_json
    def fail_pointer(path, payload):
        if path.name == "active-manifest.json":
            raise OSError("injected pointer write failure")
        original(path, payload)
    monkeypatch.setattr(dev_harness, "_write_json", fail_pointer)
    with pytest.raises(dev_harness.HarnessError, match="publication failed"):
        dev_harness._publish_active(tmp_path, item, "live")
    assert run("status", tmp_path)["status"] == "rollback_required"
    assert json.loads((tmp_path / "rollback-required.json").read_text())["source_sha"] == item["source_sha"]


def test_live_rollback_rejects_isolated_state_directory(tmp_path):
    with pytest.raises(dev_harness.HarnessError, match="repository-global"):
        run("rollback", tmp_path, manifest_id=None, dry_run=False, live=True)


def _write_schema_transition_fixture(tmp_path: Path, *, phase: str = "writers_may_have_started"):
    prev = build(tmp_path, "1" * 40)
    prev["migration_head"] = "0118_old"
    target = build(tmp_path, "2" * 40)
    target["migration_head"] = "0119_new"
    hex_chars = {"database": "a", "storage": "b", "temporal": "c"}
    for item in (prev, target):
        for comp, ch in hex_chars.items():
            item["components"][comp]["digest"] = f"sha256:{ch * 64}"
    journal = {
        "schema_version": "dev-schema-transition.v1",
        "operation_id": "upgrade-100",
        "phase": phase,
        "previous": prev,
        "target": target,
        "previous_checkout": str(tmp_path / "prev"),
        "target_checkout": str(tmp_path / "target"),
        "previous_runtime": {},
        "volumes": {"graf-dev-postgres-data": {}, "graf-dev-minio-data": {}},
        "migration_path": ["0119_new"],
        "app_was_running": False,
        "controller_pid": 1,
        "controller_start": "token",
        "snapshots": {},
    }
    journal_path = tmp_path / "schema-transition.json"
    journal_path.write_text(json.dumps(journal), encoding="utf-8")
    os.chmod(journal_path, 0o600)
    (tmp_path / "rollback-required.json").write_text(
        json.dumps({
            "schema_version": "dev-rollback-required.v1",
            "status": "rollback_required",
            "manifest_id": target["manifest_id"],
            "source_sha": target["source_sha"],
            "checked_at": "2026-12-21T00:00:00Z",
        }),
        encoding="utf-8",
    )
    return prev, target, journal_path


def test_build_for_schema_recovery_allows_same_head_only_in_forward_phase(tmp_path, monkeypatch):
    prev, target, journal_path = _write_schema_transition_fixture(tmp_path, phase="writers_may_have_started")
    active = dict(prev, status="active")
    (tmp_path / "manifests" / f"{prev['manifest_id']}.json").write_text(json.dumps(active), encoding="utf-8")
    (tmp_path / "active-manifest.json").write_text(
        json.dumps({"schema_version": "dev-active-pointer.v1", "manifest_id": prev["manifest_id"], "runtime_mode": "live", "updated_at": "2026-12-21T00:00:00Z"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(dev_harness, "_resolve_migration_head", lambda _root: "0119_new")
    replacement_sha = "3" * 40
    # Regular build stays blocked during an unfinished schema transition.
    with pytest.raises(dev_harness.HarnessError, match="unfinished schema transition"):
        run("build", tmp_path, sha=replacement_sha, feature_id="216", operator="test",
            migration_head="0119_new", dry_run=True)
    # Explicit --migration-head mismatch with checkout Alembic head is rejected.
    with pytest.raises(dev_harness.HarnessError, match="checkout Alembic head"):
        run("build", tmp_path, sha=replacement_sha, feature_id="216", operator="test",
            migration_head="0120_other", dry_run=True, for_schema_recovery=True)
    # Different migration head from transition target is rejected even if checkout matches.
    monkeypatch.setattr(dev_harness, "_resolve_migration_head", lambda _root: "0120_other")
    with pytest.raises(dev_harness.HarnessError, match="same migration_head"):
        run("build", tmp_path, sha=replacement_sha, feature_id="216", operator="test",
            migration_head="0120_other", dry_run=True, for_schema_recovery=True)
    monkeypatch.setattr(dev_harness, "_resolve_migration_head", lambda _root: "0119_new")
    # Same SHA as the broken target is rejected.
    with pytest.raises(dev_harness.HarnessError, match="must differ"):
        run("build", tmp_path, sha=target["source_sha"], feature_id="216", operator="test",
            migration_head="0119_new", dry_run=True, for_schema_recovery=True)
    # Same head with a new SHA succeeds in dry-run.
    ok = run("build", tmp_path, sha=replacement_sha, feature_id="216", operator="test",
             migration_head="0119_new", dry_run=True, for_schema_recovery=True)
    assert ok["manifest"]["migration_head"] == "0119_new"
    assert ok["manifest"]["parent_manifest_id"] == prev["manifest_id"]
    # Non-forward phases stay blocked.
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    journal["phase"] = "migrating"
    journal_path.write_text(json.dumps(journal), encoding="utf-8")
    with pytest.raises(dev_harness.HarnessError, match="writers_may_have_started"):
        run("build", tmp_path, sha=replacement_sha, feature_id="216", operator="test",
            migration_head="0119_new", dry_run=True, for_schema_recovery=True)


def test_build_for_schema_recovery_rejects_stateful_image_change_same_second_bypass_and_receipt(tmp_path, monkeypatch):
    prev, _, _ = _write_schema_transition_fixture(tmp_path, phase="writers_may_have_started")
    (tmp_path / "manifests" / f"{prev['manifest_id']}.json").write_text(json.dumps(prev), encoding="utf-8")
    (tmp_path / "active-manifest.json").write_text(
        json.dumps({"schema_version": "dev-active-pointer.v1", "manifest_id": prev["manifest_id"], "runtime_mode": "live", "updated_at": "2026-12-21T00:00:00Z"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(dev_harness, "_resolve_migration_head", lambda _root: "0119_new")
    monkeypatch.setattr(dev_harness, "now", lambda: "2026-12-21T00:00:00Z")
    replacement_sha = "4" * 40
    # Metadata-only non-dry-run build followed in the same second by --live must NOT bypass live build.
    run("build", tmp_path, sha=replacement_sha, feature_id="216", operator="test",
        migration_head="0119_new", dry_run=False, live=False, for_schema_recovery=True)
    build_calls = []
    class StatefulDriftAdapter:
        def __init__(self, _root, _state):
            pass
        def build(self, manifest, *, allow_schema_recovery=False):
            build_calls.append(allow_schema_recovery)
            assert allow_schema_recovery is True
            manifest["components"]["database"]["digest"] = "sha256:" + "9" * 64
            return {"mode": "live"}
    monkeypatch.setattr(dev_harness, "GrafLocalAdapter", StatefulDriftAdapter)
    monkeypatch.setattr(dev_harness, "state_dir", lambda **_: tmp_path)
    with pytest.raises(dev_harness.HarnessError, match="stateful image: database"):
        run("build", tmp_path, sha=replacement_sha, feature_id="216", operator="test",
            migration_head="0119_new", dry_run=False, live=True, for_schema_recovery=True)
    assert build_calls == [True]
    # Invalid receipt schema_version or ordinary operation receipt blocks recovery build.
    receipt_path = tmp_path / "rollback-required.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt_path.write_text(json.dumps({**receipt, "status": "wrong"}), encoding="utf-8")
    with pytest.raises(dev_harness.HarnessError, match="receipt is invalid"):
        run("build", tmp_path, sha=replacement_sha, feature_id="216", operator="test",
            migration_head="0119_new", dry_run=True, for_schema_recovery=True)
    receipt["operation"] = {"id": "op-1"}
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises(dev_harness.HarnessError, match="ordinary operation"):
        run("build", tmp_path, sha=replacement_sha, feature_id="216", operator="test",
            migration_head="0119_new", dry_run=True, for_schema_recovery=True)


def test_recover_schema_target_manifest_records_superseded_target_and_validates_invariants(tmp_path, monkeypatch):
    replacement_b = build(tmp_path, "5" * 40)
    replacement_c = build(tmp_path, "6" * 40)
    prev, old_target, journal_path = _write_schema_transition_fixture(tmp_path, phase="writers_may_have_started")
    for rep in (replacement_b, replacement_c):
        rep["migration_head"] = "0119_new"
        rep["parent_manifest_id"] = prev["manifest_id"]
        for comp in ("database", "storage", "temporal"):
            rep["components"][comp]["digest"] = old_target["components"][comp]["digest"]
    path_b = tmp_path / "manifests" / f"{replacement_b['manifest_id']}.json"
    path_c = tmp_path / "manifests" / f"{replacement_c['manifest_id']}.json"
    path_b.write_text(json.dumps(replacement_b), encoding="utf-8")
    path_c.write_text(json.dumps(replacement_c), encoding="utf-8")

    # Spoofed manifest_id, wrong parent_manifest_id, and mismatched actual Alembic head are rejected.
    spoofed = dict(replacement_b, manifest_id="dev-ffffffffffff")
    spoofed_path = tmp_path / "spoofed.json"
    spoofed_path.write_text(json.dumps(spoofed), encoding="utf-8")
    wrong_parent = dict(replacement_b, parent_manifest_id=old_target["manifest_id"])
    wrong_parent_path = tmp_path / "wrong-parent.json"
    wrong_parent_path.write_text(json.dumps(wrong_parent), encoding="utf-8")

    events = []
    alembic_heads = ["0119_new"]
    class FakeAdapter:
        def __init__(self, root, _state):
            self.root = root
        def _assert_supported(self):
            pass
        def _checkout_adapter(self, checkout, manifest, record=None):
            events.append(("checkout", manifest["manifest_id"]))
            return FakeAdapter(checkout, tmp_path)
        def _assert_manifest_images(self, manifest, _env):
            events.append(("images", manifest["manifest_id"]))
        def _env(self, _manifest):
            return {}
        def _checked_app_bundle(self, manifest):
            events.append(("bundle", manifest["manifest_id"]))
        def _compose_config(self, _env):
            events.append(("compose",))
        def _schema_heads(self, manifest):
            events.append(("heads", manifest["manifest_id"]))
            return list(alembic_heads)
        def _schema_stop(self, manifest):
            events.append(("stop", manifest["manifest_id"]))
        def _schema_check_volumes(self, journal):
            events.append(("volumes", journal["target"]["manifest_id"]))
        def _process_start_token(self, _pid):
            return "tok"
        def _schema_phase(self, journal, phase):
            events.append(("phase", journal["target"]["manifest_id"], phase))
            journal["phase"] = phase
            journal_path.write_text(json.dumps(journal), encoding="utf-8")
        def _schema_resume(self, journal, *, previous_adapter):
            events.append(("resume", journal["target"]["manifest_id"]))
            return {"mode": "live", "manifest": journal["target"]}
        def _mark_rollback_required(self, manifest):
            events.append(("mark_rollback", manifest["manifest_id"]))
            (tmp_path / "rollback-required.json").write_text(
                json.dumps({
                    "schema_version": "dev-rollback-required.v1",
                    "status": "rollback_required",
                    "manifest_id": manifest["manifest_id"],
                    "source_sha": manifest["source_sha"],
                    "checked_at": "2026-12-21T00:00:00Z",
                }),
                encoding="utf-8",
            )

    monkeypatch.setattr(dev_harness, "GrafLocalAdapter", FakeAdapter)
    monkeypatch.setattr(dev_harness, "state_dir", lambda **_: tmp_path)
    monkeypatch.setattr(dev_harness, "_assert_dev_environment", lambda: None)

    with pytest.raises(dev_harness.HarnessError, match="manifest_id does not match"):
        run("recover_schema", tmp_path, target_manifest=str(spoofed_path))
    with pytest.raises(dev_harness.HarnessError, match="parent_manifest_id"):
        run("recover_schema", tmp_path, target_manifest=str(wrong_parent_path))
    alembic_heads[:] = ["0120_drift"]
    with pytest.raises(dev_harness.HarnessError, match="Alembic head"):
        run("recover_schema", tmp_path, target_manifest=str(path_b))
    alembic_heads[:] = ["0119_new"]
    assert not any(ev[0] == "stop" for ev in events)

    # First replacement: A -> B; rollback-required.json is updated right away.
    result = run("recover_schema", tmp_path, target_manifest=str(path_b))
    assert result["status"] == "active"
    assert ("stop", old_target["manifest_id"]) in events
    assert ("mark_rollback", replacement_b["manifest_id"]) in events
    assert ("resume", replacement_b["manifest_id"]) in events
    saved = json.loads(journal_path.read_text(encoding="utf-8"))
    assert saved["target"]["manifest_id"] == replacement_b["manifest_id"]
    assert [item["manifest_id"] for item in saved["superseded_targets"]] == [old_target["manifest_id"]]

    # Oscillation B -> A is blocked.
    old_path = tmp_path / "old-target.json"
    old_path.write_text(json.dumps(dict(old_target, parent_manifest_id=prev["manifest_id"])), encoding="utf-8")
    with pytest.raises(dev_harness.HarnessError, match="superseded"):
        run("recover_schema", tmp_path, target_manifest=str(old_path))

    # Chained replacement B -> C works even when receipt lagged on A (crash-window resilience).
    (tmp_path / "rollback-required.json").write_text(
        json.dumps({
            "schema_version": "dev-rollback-required.v1",
            "status": "rollback_required",
            "manifest_id": old_target["manifest_id"],
            "source_sha": old_target["source_sha"],
            "checked_at": "2026-12-21T00:00:00Z",
        }),
        encoding="utf-8",
    )
    result_c = run("recover_schema", tmp_path, target_manifest=str(path_c))
    assert result_c["status"] == "active"
    saved_c = dev_harness._read_schema_transition(tmp_path)
    assert saved_c["target"]["manifest_id"] == replacement_c["manifest_id"]
    assert [item["manifest_id"] for item in saved_c["superseded_targets"]] == [old_target["manifest_id"], replacement_b["manifest_id"]]

    # Malformed superseded_targets entry (stateful drift) is rejected by _read_schema_transition.
    bad_journal = dict(saved_c)
    drifted = json.loads(json.dumps(old_target))
    drifted["components"]["database"]["digest"] = "sha256:" + "f" * 64
    bad_journal["superseded_targets"] = [drifted]
    journal_path.write_text(json.dumps(bad_journal), encoding="utf-8")
    with pytest.raises(dev_harness.HarnessError, match="stateful image mismatch"):
        dev_harness._read_schema_transition(tmp_path)


def test_build_for_schema_recovery_uses_journal_previous_when_active_points_to_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prev = dev_harness.build_manifest("1" * 40, "296", "test", "0118_old", tmp_path)
    target = dev_harness.build_manifest("2" * 40, "296", "test", "0119_new", tmp_path)
    target["parent_manifest_id"] = prev["manifest_id"]
    target["components"]["database"]["digest"] = "sha256:" + "a" * 64
    target["components"]["storage"]["digest"] = "sha256:" + "b" * 64
    target["components"]["temporal"]["digest"] = "sha256:" + "c" * 64
    journal = {
        "schema_version": "dev-schema-transition.v1",
        "operation_id": "upgrade-123456",
        "phase": "writers_may_have_started",
        "previous": prev,
        "target": target,
        "previous_checkout": str(tmp_path / "prev"),
        "target_checkout": str(tmp_path / "target"),
        "previous_runtime": {},
        "volumes": {"graf-dev-postgres-data": "v1", "graf-dev-minio-data": "v2"},
    }
    dev_harness._write_json(tmp_path / "schema-transition.json", journal)
    # Simulate a crash after _publish_active() updated active.json to target
    # before schema-transition.json was finalized to complete.
    dev_harness._write_json(tmp_path / "active.json", target)
    monkeypatch.setattr(dev_harness, "state_dir", lambda **_: tmp_path)
    monkeypatch.setattr(dev_harness, "_assert_dev_environment", lambda: None)
    monkeypatch.setattr(dev_harness, "_resolve_migration_head", lambda _root: "0119_new")

    result = run("build", tmp_path, sha="3" * 40, feature_id="296", operator="test", for_schema_recovery=True, migration_head="unknown", dry_run=True)
    assert result["manifest"]["parent_manifest_id"] == prev["manifest_id"]
