"""The deployment log parser emits only typed facts, never command output."""

import importlib.util
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "release_deploy_measurements.py"


def load():
    spec = importlib.util.spec_from_file_location("release_deploy_measurements", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_only_closed_typed_facts_leave_the_log(tmp_path):
    module = load()
    log = tmp_path / "deploy.log"
    log.write_text(
        "\n".join(
            [
                "deploy_result=pass",
                "step_duration_seconds=release_images_prepare=61",
                "step_duration_seconds=backup=12",
                "step_duration_seconds=migration=7",
                "step_duration_seconds=temporal_readiness=3",
                "step_duration_seconds=deploy_total=231",
                "step_duration_seconds=post_deploy_prepare=9",
                "step_duration_seconds=post_deploy_verify=33",
                "image_prepare_source=cache",
                "private_path=/srv/secret/meeting.wav",
                "reason=someone_else",
                "step_duration_seconds=backup=999",
                "step_duration_seconds=1; rm -rf /",
                "TOKEN=abc",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    facts = module.measurements(log.read_text().splitlines())
    # The conflicting duplicate of `backup` is suppressed rather than guessed;
    # the unique measurements and the confirmed source marker remain.
    assert facts == [
        "deploy_source=cache",
        "deploy_step=deploy_total 231",
        "deploy_step=migration 7",
        "deploy_step=post_deploy_prepare 9",
        "deploy_step=post_deploy_verify 33",
        "deploy_step=release_images_prepare 61",
    ]
    assert all("private" not in fact and "TOKEN" not in fact for fact in facts)


def test_missing_or_unreadable_log_is_not_an_error(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(tmp_path / "absent.log")],
        capture_output=True,
        timeout=10,
    )
    assert proc.returncode == 0 and proc.stdout == b"" and proc.stderr == b""


def test_contradictory_source_markers_are_not_guessed(tmp_path):
    module = load()
    facts = module.measurements(
        ["image_prepare_source=build", "image_prepare_source=cache"]
    )
    assert facts == []
