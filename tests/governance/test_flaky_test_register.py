"""Operator evidence only. These synthetic cases never run product tests."""

import hashlib
import importlib.util
import json
from pathlib import Path
import stat
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "flaky_test_register.py"
TEST = "tests/integration/test_billing_fair_use_operator.py::test_x[repeatable read]"
SAFE_TEST = TEST.partition("[")[0] + "[sha256:" + hashlib.sha256(b"repeatable read").hexdigest() + "]"
PROFILE = {"sha": "a" * 40, "environment": "b" * 64, "inputs": "c" * 64}
ADD = ["add", "--test", TEST, "--owner", "team", "--due", "2026-12-24", "--cause", "race"]
BIND = ["--sha", PROFILE["sha"], "--environment", PROFILE["environment"], "--inputs", PROFILE["inputs"]]


def load():
    spec = importlib.util.spec_from_file_location("flaky_test_register", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(tmp_path, *args):
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--register", str(tmp_path / "register.json"), *args],
        capture_output=True, text=True, timeout=15,
    )


def execution(index, **changes):
    return {**PROFILE, "test": SAFE_TEST, "execution_id": hashlib.sha256(str(index).encode()).hexdigest(),
            "result": "passed", "executed": True, "retries": 0, "assertions_preserved": True, **changes}


def series(size):
    module = load()
    data = {"schema_version": 2, "tests": {}}
    entry = module.record(data, TEST, "team", "2026-12-24", "race", **PROFILE)
    for index in range(size):
        module.succeed(data, TEST, execution(index))
    return module, data, entry


def test_fifty_successes_are_required_and_failure_resets():
    module, data, entry = series(49)
    with pytest.raises(module.Refused):
        module.observe(data, TEST)
    module.fail(data, TEST)
    assert entry["state"] == "fixing" and entry["consecutive_successes"] == 0
    with pytest.raises(module.Refused):
        module.succeed(data, TEST, execution(1))
    for index in range(50, 100):
        module.succeed(data, TEST, execution(index))
    assert entry["state"] == "verifying"
    module.observe(data, TEST)
    assert entry["state"] == "observed"
    module.fail(data, TEST)
    assert entry["state"] == "fixing" and entry["consecutive_successes"] == 0


@pytest.mark.parametrize("changes", [{"sha": "f" * 40}, {"environment": "d" * 64}, {"inputs": "e" * 64},
                                     {"cause": "another cause"}])
def test_change_restarts_series_even_after_observation(changes):
    module, data, entry = series(49)
    metadata = {"cause": "race", **PROFILE}
    module.record(data, TEST, "new-owner", "2026-12-25", **metadata)
    assert entry["consecutive_successes"] == 49
    module.succeed(data, TEST, execution(49))
    module.observe(data, TEST)
    module.record(data, TEST, "team", "2026-12-25", **{**metadata, **changes})
    assert entry["consecutive_successes"] == 0 and entry["state"] == "open"
    with pytest.raises(module.Refused):
        module.observe(data, TEST)
    with pytest.raises(module.Refused):
        module.succeed(data, TEST, execution(49))


@pytest.mark.parametrize("changes", [{"sha": "f" * 40}, {"environment": "d" * 64}, {"inputs": "e" * 64},
                                     {"test": "t.py::test"}, {"execution_id": "invalid"}])
def test_foreign_or_unidentified_evidence_cannot_finish_series(changes):
    module, data, entry = series(49)
    with pytest.raises(module.Refused):
        module.succeed(data, TEST, execution(50, **changes))
    assert entry["consecutive_successes"] == 49


@pytest.mark.parametrize("changes", [{"result": "skipped"}, {"executed": False}, {"retries": 1},
                                     {"assertions_preserved": False}, {"executed": 1}, {"retries": False}])
def test_interrupted_series_is_persistently_reset(tmp_path, changes):
    module, data, entry = series(49)
    module.persist(tmp_path / "register.json", data)
    path = tmp_path / "execution.json"
    path.write_text(json.dumps(execution(50, **changes)))
    proc = run(tmp_path, "success", "--test", TEST, "--evidence", str(path))
    assert proc.returncode == 1 and "series_interrupted" in proc.stderr
    row, = json.loads(run(tmp_path, "list", "--json").stdout).values()
    assert row["state"] == "fixing" and row["consecutive_successes"] == 0


def test_cli_preserves_old_register_but_requires_fresh_evidence(tmp_path):
    path = tmp_path / "register.json"
    old = {"owner": "team", "cause": "race", "due": "2026-12-24", "state": "verifying",
           "consecutive_successes": 50, "failures": 1}
    path.write_text(json.dumps({"schema_version": 1, "tests": {TEST: old}}))
    before = path.read_bytes()
    listing = run(tmp_path, "list", "--json")
    assert listing.returncode == 0 and "repeatable read" not in listing.stdout
    assert run(tmp_path, "observe", "--test", TEST).returncode == 1
    assert run(tmp_path, "success", "--test", TEST).returncode == 1
    assert path.read_bytes() == before
    assert run(tmp_path, *ADD, *BIND).returncode == 0
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(execution(1)))
    args = ("success", "--test", TEST, "--evidence", str(evidence))
    assert run(tmp_path, *args).returncode == 0
    assert run(tmp_path, *args).returncode == 1
    assert "repeatable read" not in path.read_text()
    row, = json.loads(path.read_bytes())["tests"].values()
    assert row["consecutive_successes"] == 1 and row["failures"] == 1
    assert run(tmp_path, "failure", "--test", TEST).returncode == 0
    assert run(tmp_path, "observe", "--test", TEST).returncode == 1


def test_close_requires_cause_and_known_test(tmp_path):
    module, data, entry = series(50)
    entry["cause"] = ""
    module.persist(tmp_path / "register.json", data)
    assert run(tmp_path, "observe", "--test", TEST).returncode == 1
    assert run(tmp_path, "success", "--test", "t/unknown.py::test").returncode == 1


def test_cli_cannot_reuse_49_successes_after_cause_change(tmp_path):
    module, data, entry = series(49)
    module.persist(tmp_path / "register.json", data)
    assert run(tmp_path, *ADD[:-1], "new cause", *BIND).returncode == 0
    evidence = tmp_path / "execution.json"
    evidence.write_text(json.dumps(execution(49)))
    assert run(tmp_path, "success", "--test", TEST, "--evidence", str(evidence)).returncode == 0
    assert run(tmp_path, "observe", "--test", TEST).returncode == 1
    assert module.load(tmp_path / "register.json")["tests"][SAFE_TEST]["consecutive_successes"] == 1


def test_cli_verifies_unique_ids_before_observation(tmp_path):
    module, data, entry = series(50)
    path = tmp_path / "register.json"
    module.persist(path, data)
    assert run(tmp_path, "observe", "--test", TEST).returncode == 0
    entry["execution_ids"][-1] = entry["execution_ids"][0]
    module.persist(path, data)
    assert run(tmp_path, "observe", "--test", TEST).returncode == 1


def test_invalid_owner_date_and_test_id_are_refused(tmp_path):
    for index, value in ((4, " "), (6, "24.12.2026"), (2, "bad\nid"), (8, " "), (10, "abcd"), (12, "dev")):
        args = ADD + BIND
        args[index] = value
        assert run(tmp_path, *args).returncode == 1
    assert not (tmp_path / "register.json").exists()


def test_register_file_is_private_and_atomic(tmp_path):
    assert run(tmp_path, *ADD, *BIND).returncode == 0
    path = tmp_path / "register.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    for payload in ("{", '{"schema_version": 2, "tests": {"x": null}}'):
        path.write_text(payload)
        proc = run(tmp_path, "list")
        assert proc.returncode == 1 and "Traceback" not in proc.stderr
        assert path.read_text() == payload
