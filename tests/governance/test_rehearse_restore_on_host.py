"""The weekly restore rehearsal that runs on the production host itself."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "infra/scripts/rehearse-restore-on-host.sh"


def make_backup(root: Path, name: str, *, dump: bool = True, objects: bool = True) -> Path:
    directory = root / "backups" / name
    directory.mkdir(parents=True)
    if dump:
        (directory / "postgres.dump").write_bytes(b"dump")
    if objects:
        (directory / "minio-objects").mkdir()
    return directory


def fake_rehearsal(tmp_path: Path, *, verdict: str = "pass", exit_code: int = 0) -> Path:
    fake = tmp_path / "fake-rehearsal.sh"
    fake.write_text(
        "#!/bin/sh\n"
        'echo "reference=$RESTORE_BACKUP_REFERENCE"\n'
        f'echo "restore_rehearsal_result={verdict}"\n'
        f"exit {exit_code}\n"
    )
    fake.chmod(0o700)
    return fake


def run(tmp_path: Path, fake: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    environment = {
        "PATH": os.environ["PATH"],
        "TWOBRAIN_DEPLOY_PATH": str(tmp_path),
        "TWOBRAIN_REHEARSAL_LOG_DIR": str(tmp_path / "logs"),
        "TWOBRAIN_REHEARSAL_SCRIPT": str(fake),
        **extra,
    }
    return subprocess.run(
        ["sh", str(SCRIPT)], env=environment, capture_output=True, text=True, timeout=30, check=False,
    )


def test_picks_the_newest_complete_backup_and_reports_pass(tmp_path: Path) -> None:
    make_backup(tmp_path, "20261201T010101Z")
    newest = make_backup(tmp_path, "20261210T010101Z")
    make_backup(tmp_path, "20261211T010101Z", objects=False)  # partial: skipped
    make_backup(tmp_path, "not-a-backup")
    result = run(tmp_path, fake_rehearsal(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"reference={newest}" in result.stdout
    assert "restore_rehearsal_host_result=pass" in result.stdout
    assert (tmp_path / "logs/last-result").read_text().startswith("pass ")


def test_symlinked_backup_is_never_used(tmp_path: Path) -> None:
    real = make_backup(tmp_path, "20261201T010101Z")
    (tmp_path / "backups/20261212T010101Z").symlink_to(real)
    result = run(tmp_path, fake_rehearsal(tmp_path))
    assert f"reference={real}" in result.stdout


def test_no_backup_blocks_without_running_the_rehearsal(tmp_path: Path) -> None:
    (tmp_path / "backups").mkdir()
    result = run(tmp_path, fake_rehearsal(tmp_path))
    assert result.returncode == 1
    assert "reason=backup_reference_missing" in result.stdout
    assert (tmp_path / "logs/last-result").read_text().startswith("blocked ")


def test_failed_rehearsal_makes_the_unit_fail(tmp_path: Path) -> None:
    make_backup(tmp_path, "20261201T010101Z")
    result = run(tmp_path, fake_rehearsal(tmp_path, verdict="fail", exit_code=3))
    assert result.returncode == 1
    assert "reason=restore_rehearsal_failed" in result.stdout


def test_zero_exit_without_a_pass_receipt_is_not_a_pass(tmp_path: Path) -> None:
    make_backup(tmp_path, "20261201T010101Z")
    result = run(tmp_path, fake_rehearsal(tmp_path, verdict="skipped"))
    assert result.returncode == 1
    assert "restore_rehearsal_host_result=pass" not in result.stdout


def test_only_the_newest_logs_are_kept(tmp_path: Path) -> None:
    make_backup(tmp_path, "20261201T010101Z")
    logs = tmp_path / "logs"
    logs.mkdir()
    for index in range(5):
        (logs / f"rehearse-2026010{index}T000000Z.log").write_text("old")
    result = run(tmp_path, fake_rehearsal(tmp_path), TWOBRAIN_REHEARSAL_KEEP_LOGS="3")
    assert result.returncode == 0
    assert len(list(logs.glob("rehearse-*.log"))) == 3


def test_units_point_at_the_script_and_run_weekly_with_catch_up() -> None:
    service = (ROOT / "infra/systemd/graf-restore-rehearsal.service").read_text()
    timer = (ROOT / "infra/systemd/graf-restore-rehearsal.timer").read_text()
    assert "ExecStart=/opt/projects/2brain-rec/infra/scripts/rehearse-restore-on-host.sh" in service
    assert "Type=oneshot" in service and "IOSchedulingClass=idle" in service
    assert "TimeoutStartSec=4h" in service
    # root cannot use the deploy user's checkout (git "dubious ownership").
    assert "User=yan" in service and "User=root" not in service
    assert "LogsDirectory=graf-restore-rehearsal" in service
    assert "OnCalendar=Sun " in timer and "Persistent=true" in timer
    assert "Unit=graf-restore-rehearsal.service" in timer
