from __future__ import annotations

import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "infra/scripts/prune-rec-backups.sh"


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SCRIPT), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def dated(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir()
    (path / "backup.passed").write_text("pass", encoding="utf-8")
    (path / "postgres.dump").write_text("dump", encoding="utf-8")
    (path / "schema.sql").write_text("schema", encoding="utf-8")
    (path / "inventory.jsonl").write_text("{}\n", encoding="utf-8")
    (path / "checksums.sha256").write_text("checksum", encoding="utf-8")
    (path / "minio-objects").mkdir()
    return path


def dated_postgres_only(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir()
    (path / "backup.passed").write_text(
        f"backup_result=pass\nbackup_scope=postgres_only\nminio_backup=offsite_hetzner_restic\nbackup_reference={path}\n",
        encoding="utf-8",
    )
    (path / "postgres.dump").write_text("dump", encoding="utf-8")
    (path / "schema.sql").write_text("schema", encoding="utf-8")
    (path / "inventory.jsonl").write_text("{}\n", encoding="utf-8")
    (path / "checksums.sha256").write_text("checksum", encoding="utf-8")
    return path


def partial_backup(root: Path, name: str) -> Path:
    """The real shape after a minio-stage failure: artifacts but no marker."""

    path = root / name
    path.mkdir()
    (path / "postgres.dump").write_text("dump", encoding="utf-8")
    (path / "schema.sql").write_text("schema", encoding="utf-8")
    (path / "inventory.jsonl").write_text("{}\n", encoding="utf-8")
    (path / "checksums.sha256").write_text("checksum", encoding="utf-8")
    (path / "minio-objects").mkdir()
    return path


def unowned_dated(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir()
    (path / "marker").write_text("x", encoding="utf-8")
    return path


def test_dry_run_changes_nothing_and_keeps_newest(tmp_path: Path) -> None:
    old = dated(tmp_path, "20200101T000000Z")
    newest = dated(tmp_path, "20210101T000000Z")

    result = run("--dry-run", "--backup-root", str(tmp_path), "--older-than-days", "30")

    assert result.returncode == 0, result.stderr
    assert "candidate_count=1" in result.stdout
    assert "deleted_count=0" in result.stdout
    assert old.is_dir()
    assert newest.is_dir()


def test_execute_removes_only_old_owned_directory(tmp_path: Path) -> None:
    old = dated(tmp_path, "20200101T000000Z")
    newest = dated(tmp_path, "20210101T000000Z")
    foreign = tmp_path / "not-a-backup"
    foreign.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "20220101T000000Z"
    os.symlink(outside, link)

    result = run("--execute", "--backup-root", str(tmp_path), "--older-than-days", "30")

    assert result.returncode == 0, result.stderr
    assert "deleted_count=1" in result.stdout
    assert not old.exists()
    assert newest.is_dir()
    assert foreign.is_dir()
    assert outside.is_dir()
    assert link.is_symlink()


def test_dated_foreign_directory_is_not_removed(tmp_path: Path) -> None:
    old_owned = dated(tmp_path, "20200101T000000Z")
    newest_owned = dated(tmp_path, "20210101T000000Z")
    foreign = unowned_dated(tmp_path, "20190101T000000Z")

    result = run("--execute", "--backup-root", str(tmp_path), "--older-than-days", "30")

    assert result.returncode == 0, result.stderr
    assert not old_owned.exists()
    assert newest_owned.is_dir()
    assert foreign.is_dir()
    assert str(tmp_path) not in result.stdout


def test_failed_newest_backup_keeps_newest_verified(tmp_path: Path) -> None:
    oldest = dated(tmp_path, "20190101T000000Z")
    newest_verified = dated(tmp_path, "20200101T000000Z")
    failed_newest = unowned_dated(tmp_path, "20210101T000000Z")

    result = run("--execute", "--backup-root", str(tmp_path), "--older-than-days", "30")

    assert result.returncode == 0, result.stderr
    assert failed_newest.is_dir()
    assert newest_verified.is_dir()
    assert not oldest.exists()


def test_minio_stage_failure_does_not_unlock_last_good_backup(tmp_path: Path) -> None:
    oldest = dated(tmp_path, "20190101T000000Z")
    last_good = dated(tmp_path, "20200101T000000Z")
    partial_newest = partial_backup(tmp_path, "20210101T000000Z")

    result = run("--execute", "--backup-root", str(tmp_path), "--older-than-days", "30")

    assert result.returncode == 0, result.stderr
    assert partial_newest.is_dir()
    assert last_good.is_dir()
    assert not oldest.exists()


def test_invalid_root_returns_two(tmp_path: Path) -> None:
    result = run("--dry-run", "--backup-root", str(tmp_path / "missing"))

    assert result.returncode == 2
    assert "prune_result=failed" in result.stderr


def test_symlink_root_is_rejected(tmp_path: Path) -> None:
    real_root = tmp_path / "real-backups"
    real_root.mkdir()
    dated(real_root, "20200101T000000Z")
    link = tmp_path / "backups-link"
    os.symlink(real_root, link)

    result = run("--dry-run", "--backup-root", str(link))

    assert result.returncode == 2
    assert "reason=backup_root_symlink" in result.stderr
    assert (real_root / "20200101T000000Z").is_dir()


def test_incomplete_owned_backup_is_never_deleted(tmp_path: Path) -> None:
    complete_old = dated(tmp_path, "20190101T000000Z")
    newest = dated(tmp_path, "20200101T000000Z")
    incomplete_old = dated(tmp_path, "20180101T000000Z")
    (incomplete_old / "schema.sql").unlink()

    result = run("--execute", "--backup-root", str(tmp_path), "--older-than-days", "30")

    assert result.returncode == 0, result.stderr
    assert not complete_old.exists()
    assert newest.is_dir()
    assert incomplete_old.is_dir()


def test_deletion_failure_returns_three(tmp_path: Path) -> None:
    old = dated(tmp_path, "20190101T000000Z")
    newest = dated(tmp_path, "20200101T000000Z")
    # A directory without write permission cannot have its entries unlinked.
    nested = old / "minio-objects"
    nested.mkdir(exist_ok=True)
    (nested / "object").write_text("x", encoding="utf-8")
    old.chmod(0o500)
    try:
        result = run("--execute", "--backup-root", str(tmp_path), "--older-than-days", "30")
    finally:
        old.chmod(0o700)

    assert result.returncode == 3, result.stdout + result.stderr
    assert "prune_result=partial_failure" in result.stdout
    assert old.is_dir()
    assert newest.is_dir()


def test_keep_last_keeps_the_newest_verified_backups_whatever_their_age(tmp_path: Path) -> None:
    # Backups made hours apart: age alone would keep all of them (15 GB each).
    names = [f"2026110{day}T120000Z" for day in range(1, 7)]
    paths = [dated(tmp_path, name) for name in names]

    result = run("--execute", "--backup-root", str(tmp_path), "--keep-last", "3")

    assert result.returncode == 0, result.stderr
    assert "deleted_count=3" in result.stdout
    assert [p.exists() for p in paths] == [False, False, False, True, True, True]


def test_keep_last_never_counts_a_failed_backup_as_a_kept_one(tmp_path: Path) -> None:
    good = [dated(tmp_path, f"2026110{day}T120000Z") for day in range(1, 4)]
    failed = partial_backup(tmp_path, "20261109T120000Z")

    result = run("--execute", "--backup-root", str(tmp_path), "--keep-last", "2")

    assert result.returncode == 0, result.stderr
    assert failed.exists()  # without the marker it is never ours to delete
    assert [p.exists() for p in good] == [False, True, True]


def test_keep_last_never_touches_foreign_directories_or_symlinks(tmp_path: Path) -> None:
    dated(tmp_path, "20261211T120000Z")
    newest = dated(tmp_path, "20261212T120000Z")
    foreign = unowned_dated(tmp_path, "20261201T120000Z")
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    link = tmp_path / "20261202T120000Z"
    link.symlink_to(outside)

    result = run("--execute", "--backup-root", str(tmp_path), "--keep-last", "1")

    assert result.returncode == 0, result.stderr
    assert newest.exists() and foreign.exists() and outside.exists() and link.is_symlink()


def test_keep_last_must_be_a_positive_number(tmp_path: Path) -> None:
    dated(tmp_path, "20261211T120000Z")

    result = run("--execute", "--backup-root", str(tmp_path), "--keep-last", "0")

    assert result.returncode == 2
    assert "invalid_keep_last" in result.stderr


def test_age_rule_is_still_the_default_without_keep_last(tmp_path: Path) -> None:
    stamp = "%Y%m%dT%H%M%SZ"
    now = datetime.now(timezone.utc)
    young = dated(tmp_path, now.strftime(stamp))
    recent = dated(tmp_path, (now - timedelta(days=10)).strftime(stamp))
    old = dated(tmp_path, (now - timedelta(days=40)).strftime(stamp))

    result = run("--execute", "--backup-root", str(tmp_path))

    assert result.returncode == 0, result.stderr
    assert young.exists() and recent.exists() and not old.exists()


def test_postgres_only_backups_are_owned_and_pruned_by_keep_last(tmp_path: Path) -> None:
    paths = [dated_postgres_only(tmp_path, f"2026120{day}T120000Z") for day in range(1, 6)]

    result = run("--execute", "--backup-root", str(tmp_path), "--keep-last", "3")

    assert result.returncode == 0, result.stderr
    assert "deleted_count=2" in result.stdout
    assert [p.exists() for p in paths] == [False, False, True, True, True]


def test_postgres_only_backups_prune_older_full_backups_too(tmp_path: Path) -> None:
    old_full = dated(tmp_path, "20261201T120000Z")
    newer_pg_1 = dated_postgres_only(tmp_path, "20261202T120000Z")
    newer_pg_2 = dated_postgres_only(tmp_path, "20261203T120000Z")
    newer_pg_3 = dated_postgres_only(tmp_path, "20261204T120000Z")

    result = run("--execute", "--backup-root", str(tmp_path), "--keep-last", "3")

    assert result.returncode == 0, result.stderr
    assert "deleted_count=1" in result.stdout
    assert not old_full.exists()
    assert newer_pg_1.exists() and newer_pg_2.exists() and newer_pg_3.exists()


def test_directory_without_minio_and_without_postgres_only_scope_is_never_deleted(tmp_path: Path) -> None:
    ambiguous = dated_postgres_only(tmp_path, "20200101T000000Z")
    (ambiguous / "backup.passed").write_text("backup_result=pass\n", encoding="utf-8")
    newest = dated_postgres_only(tmp_path, "20261212T120000Z")

    result = run("--execute", "--backup-root", str(tmp_path), "--older-than-days", "30")

    assert result.returncode == 0, result.stderr
    assert "deleted_count=0" in result.stdout
    assert ambiguous.exists() and newest.exists()


def test_failed_postgres_only_backup_never_unlocks_last_good_backup(tmp_path: Path) -> None:
    oldest = dated_postgres_only(tmp_path, "20261201T120000Z")
    last_good = dated_postgres_only(tmp_path, "20261202T120000Z")
    failed = dated_postgres_only(tmp_path, "20261203T120000Z")
    (failed / "backup.passed").unlink()

    result = run("--execute", "--backup-root", str(tmp_path), "--keep-last", "1")

    assert result.returncode == 0, result.stderr
    assert not oldest.exists()
    assert last_good.exists()
    assert failed.exists()
