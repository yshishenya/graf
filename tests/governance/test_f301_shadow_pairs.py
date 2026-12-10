"""Offline contract for paired shadow statistics (no verdict below N=20)."""

import importlib.util
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "f301_shadow_pairs.py"


def load():
    spec = importlib.util.spec_from_file_location("f301_shadow_pairs", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pair(index, main=10, shadow=12, **extra):
    row = {
        "pr": index,
        "class": "sources",
        "head_sha": "a" * 40,
        "main_started_at": "2026-12-01T00:00:00Z",
        "main_finished_at": f"2026-12-01T00:{main:02d}:00Z",
        "shadow_started_at": "2026-12-01T00:00:00Z",
        "shadow_finished_at": f"2026-12-01T00:{shadow:02d}:00Z",
        "runner": "ubuntu-24.04",
        "shadow_runner": "ubuntu-24.04",
        "cache": "warm",
        "main_status": "success",
        "shadow_status": "success",
    }
    row.update(extra)
    return row


def test_below_twenty_pairs_never_claims_thresholds():
    result = load().summarize([pair(i) for i in range(19)])
    assert result["pairs"] == 19
    assert result["thresholds_met"] is None
    assert result["delta_p95_minutes"] == 2.0


def test_incomparable_pairs_are_excluded_not_averaged():
    rows = [pair(i) for i in range(20)]
    rows.append(pair(99, cache="unknown"))
    rows.append(pair(100, shadow_runner="ubuntu-22.04"))
    rows.extend(pair(101 + i, shadow=59) for i in range(3))
    result = load().summarize(rows)
    assert result["pairs"] == 23
    assert len(result["excluded"]) == 2
    assert result["thresholds_met"] is False
    assert result["failures"] == 0


def test_twenty_comparable_pairs_can_meet_both_thresholds():
    rows = [pair(i, main=10, shadow=13) for i in range(20)]
    result = load().summarize(rows)
    assert result["pairs"] == 20
    assert result["delta_p95_minutes"] == 3.0
    assert result["shadow_p95_minutes"] == 13.0
    assert result["thresholds_met"] is True


def test_cli_refuses_unreadable_input_without_traceback(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--pairs", str(tmp_path / "absent.json")],
        capture_output=True, text=True, timeout=15,
    )
    assert proc.returncode == 1 and "cannot read pairs" in proc.stderr
    assert "Traceback" not in proc.stderr
