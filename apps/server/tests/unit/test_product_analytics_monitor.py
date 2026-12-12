"""T123 output and process boundaries."""

import importlib.util
import json
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[4] / "infra/scripts/product-analytics-monitor.py"
SPEC = importlib.util.spec_from_file_location("product_analytics_monitor", SCRIPT)
monitor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(monitor)


def args(path):
    return monitor.parse_args([
        "--since", "2026-01-05", "--until", "2026-01-12",
        "--service", "synthetic", "--expected-database", "example",
        "--operator-id", "synthetic", "--output-dir", str(path),
    ])


def snapshot():
    totals = dict.fromkeys(monitor.TOTALS, 0)
    data = {**totals, **{section: {} for section in monitor.STATES}, "cohorts": []}
    return {"status": "measured", "since": "2026-01-05", "until": "2026-01-12",
            "snapshot_utc": "2026-01-12T00:00:00+00:00", "scopes": dict.fromkeys(monitor.SCOPES, data)}


def test_closed_files_are_replaced_with_unavailable_on_timeout(tmp_path, monkeypatch):
    output = tmp_path / "reports"
    monkeypatch.setattr(monitor, "read_snapshot", lambda _: snapshot())
    assert monitor.run(args(output)) == "measured"
    assert stat.S_IMODE(output.stat().st_mode) == 0o700
    for name in ("report.html", "report.json"):
        assert stat.S_IMODE((output / name).stat().st_mode) == 0o600

    def timed_out(_):
        raise subprocess.TimeoutExpired(["synthetic"], 35, stderr=b"private diagnostic")

    monkeypatch.setattr(monitor, "read_snapshot", timed_out)
    assert monitor.run(args(output)) == "unavailable"
    data = json.loads((output / "report.json").read_text())
    assert data["status"] == "unavailable" and "scopes" not in data
    html = (output / "report.html").read_text()
    assert "Данные недоступны" in html and "private diagnostic" not in html
    assert sorted(item.name for item in output.iterdir()) == ["report.html", "report.json"]


@pytest.mark.parametrize("target", ["report.html", "report.json", "directory"])
def test_refuses_symlink_without_following_it(tmp_path, target):
    output = tmp_path / "reports"
    if target == "directory":
        destination = tmp_path / "destination"
        destination.mkdir(mode=0o700)
        output.symlink_to(destination, target_is_directory=True)
        with pytest.raises(OSError):
            monitor.run(args(output))
        assert not list(destination.iterdir())
    else:
        output.mkdir(mode=0o700)
        destination = tmp_path / "private.txt"
        destination.write_text("original")
        (output / target).symlink_to(destination)
        with pytest.raises(monitor.ReportUnavailable):
            monitor.run(args(output))
        assert destination.read_text() == "original"


def test_schema_rejects_private_payload_and_malformed_counts():
    payload = snapshot()
    inputs = args("/tmp/example")
    monitor.validate_snapshot(payload, inputs.since, inputs.until)
    payload["scopes"]["all_active"]["processing"]["unexpected private content"] = 1
    with pytest.raises(monitor.ReportUnavailable):
        monitor.validate_snapshot(payload, inputs.since, inputs.until)
    payload = snapshot()
    payload["scopes"]["all_active"]["new_accounts"] = True
    with pytest.raises(monitor.ReportUnavailable):
        monitor.validate_snapshot(payload, inputs.since, inputs.until)


def test_sql_client_uses_explicit_service_and_arguments():
    inputs = args("/tmp/example")
    assert inputs.service == "synthetic"
    with pytest.raises(ValueError):
        monitor.safe_label("name host=other")
    with pytest.raises(ValueError):
        monitor.utc_date("20260105")


def test_refuses_parent_symlink_before_creating_output(tmp_path):
    destination = tmp_path / "destination"
    destination.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(destination, target_is_directory=True)
    with pytest.raises(OSError):
        monitor.run(args(alias / "reports"))
    assert not list(destination.iterdir())


def test_io_error_after_first_measured_file_invalidates_both_outputs(tmp_path, monkeypatch):
    output = tmp_path / "reports"
    write_file = monitor.write_file
    monkeypatch.setattr(monitor, "read_snapshot", lambda _: snapshot())

    def fail_measured_html(directory, name, contents):
        if name == "report.html" and "<h2>" in contents:
            assert json.loads((output / "report.json").read_text())["status"] == "measured"
            raise OSError("synthetic failure after the first measured file")
        write_file(directory, name, contents)

    monkeypatch.setattr(monitor, "write_file", fail_measured_html)
    assert monitor.run(args(output)) == "unavailable"
    assert "scopes" not in json.loads((output / "report.json").read_text())
    assert "<h2>" not in (output / "report.html").read_text()


def test_failure_while_invalidating_stale_output_leaves_no_old_report(tmp_path, monkeypatch):
    output = tmp_path / "reports"
    monkeypatch.setattr(monitor, "read_snapshot", lambda _: snapshot())
    assert monitor.run(args(output)) == "measured"
    write_file = monitor.write_file

    def fail_unavailable_html(directory, name, contents):
        if name == "report.html":
            raise OSError("synthetic failure before querying")
        write_file(directory, name, contents)

    monkeypatch.setattr(monitor, "write_file", fail_unavailable_html)
    with pytest.raises(OSError):
        monitor.run(args(output))
    assert not list(output.iterdir())
