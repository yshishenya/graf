"""Offline contract for the flaky-test register (no gate changes, no code edits)."""

import importlib.util
import json
import stat
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "flaky_test_register.py"
TEST = "tests/integration/test_billing_fair_use_operator.py::test_x[repeatable read]"


def load():
    spec = importlib.util.spec_from_file_location("flaky_test_register", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(tmp_path, *args):
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--register", str(tmp_path / "register.json"), *args],
        capture_output=True,
        text=True,
        timeout=15,
    )


def add(tmp_path):
    proc = run(tmp_path, "add", "--test", TEST, "--owner", "team", "--due", "2026-12-24", "--cause", "race")
    assert proc.returncode == 0, proc.stderr


def test_fifty_successes_are_required_and_failure_resets(tmp_path):
    add(tmp_path)
    for _ in range(49):
        assert run(tmp_path, "success", "--test", TEST).returncode == 0
    assert run(tmp_path, "observe", "--test", TEST).returncode == 1  # still not verified
    failed = run(tmp_path, "failure", "--test", TEST)
    assert failed.returncode == 0
    data = json.loads((tmp_path / "register.json").read_text())
    assert data["tests"][TEST]["consecutive_successes"] == 0
    assert data["tests"][TEST]["state"] == "fixing"
    for _ in range(50):
        assert run(tmp_path, "success", "--test", TEST).returncode == 0
    assert run(tmp_path, "observe", "--test", TEST).returncode == 0
    data = json.loads((tmp_path / "register.json").read_text())
    assert data["tests"][TEST]["state"] == "observed"


def test_close_requires_cause_and_known_test(tmp_path):
    add(tmp_path)
    for _ in range(50):
        run(tmp_path, "success", "--test", TEST)
    data = json.loads((tmp_path / "register.json").read_text())
    data["tests"][TEST]["cause"] = ""
    (tmp_path / "register.json").write_text(json.dumps(data))
    assert run(tmp_path, "observe", "--test", TEST).returncode == 1
    assert run(tmp_path, "success", "--test", "t/unknown.py::test").returncode == 1


def test_invalid_owner_date_and_test_id_are_refused(tmp_path):
    for args in (
        ("add", "--test", TEST, "--owner", " ", "--due", "2026-12-24", "--cause", "race"),
        ("add", "--test", TEST, "--owner", "team", "--due", "24.12.2026", "--cause", "race"),
        ("add", "--test", "bad\nid", "--owner", "team", "--due", "2026-12-24", "--cause", "race"),
        ("add", "--test", TEST, "--owner", "team", "--due", "2026-12-24", "--cause", " "),
    ):
        assert run(tmp_path, *args).returncode == 1
    assert not (tmp_path / "register.json").exists()


def test_register_file_is_private_and_atomic(tmp_path):
    add(tmp_path)
    path = tmp_path / "register.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    before = path.read_bytes()
    broken = tmp_path / "broken.json"
    broken.write_text("{")
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--register", str(broken), "list"],
        capture_output=True, text=True, timeout=15,
    )
    assert proc.returncode == 1 and "Traceback" not in proc.stderr
    assert broken.read_text() == "{"
    assert path.read_bytes() == before
