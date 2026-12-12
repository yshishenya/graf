from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "infra/scripts/prune-retained-images.py"


def image(letter: str) -> str:
    return "sha256:" + letter * 64


def make_state(root: Path, attempts: dict[str, list[str]], active: str) -> Path:
    state = root / "state"
    for index, (name, images) in enumerate(attempts.items()):
        directory = state / "attempts" / name
        directory.mkdir(parents=True)
        (directory / "candidate.json").write_text(
            json.dumps({"images": {f"svc{i}": {"image": value} for i, value in enumerate(images)}}),
            encoding="utf-8",
        )
        os.utime(directory, (1_000_000 + index, 1_000_000 + index))
    (state / "active.json").write_text(json.dumps({"attempt": active}), encoding="utf-8")
    return state


def fake_docker(root: Path, retained: dict[str, str], in_use: list[str]) -> dict[str, str]:
    """A docker that lists retained tags, reports used images and logs removals."""
    bin_dir = root / "bin"
    bin_dir.mkdir()
    log = root / "docker.log"
    table = root / "retained.txt"
    table.write_text("".join(f"{tag} {ident}\n" for tag, ident in retained.items()), encoding="utf-8")
    used = root / "used.txt"
    used.write_text("\n".join(in_use) + "\n", encoding="utf-8")
    script = bin_dir / "docker"
    script.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> "{log}"\n'
        'case "$1" in\n'
        f'  ps) echo c1 ;;\n'
        f'  inspect) cat "{used}" ;;\n'
        f'  image) if [ "$2" = ls ]; then cat "{table}"; else exit 0; fi ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return {"PATH": f"{bin_dir}:{os.environ['PATH']}", "DOCKER_LOG": str(log)}


def run(root: Path, state: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--state-dir", str(state), *args],
        capture_output=True, text=True, check=False, env={**os.environ, **env},
    )


def removed(root: Path) -> list[str]:
    log = (root / "docker.log").read_text(encoding="utf-8").splitlines()
    return [line.split()[-1] for line in log if line.startswith("image rm ")]


def test_old_images_are_untagged_and_recent_or_running_ones_are_kept(tmp_path: Path) -> None:
    a, b, c, d, e = (image(x) for x in "abcde")
    attempts = {f"{i:032x}": [img] for i, img in enumerate([a, b, c], start=1)}
    state = make_state(tmp_path, attempts, active=f"{3:032x}")
    env = fake_docker(tmp_path, {a[7:]: a, b[7:]: b, c[7:]: c, d[7:]: d, e[7:]: e}, in_use=[e])

    result = run(tmp_path, state, env, "--execute", "--keep-attempts", "2")

    assert result.returncode == 0, result.stderr
    # attempts 2 and 3 are the newest two; 1 is old; d is unknown; e still runs
    assert removed(tmp_path) == [f"graf-release/retained:{a[7:]}", f"graf-release/retained:{d[7:]}"]
    assert "removed_count=2" in result.stdout


def test_dry_run_removes_nothing(tmp_path: Path) -> None:
    a, b = image("a"), image("b")
    state = make_state(tmp_path, {f"{1:032x}": [a], f"{2:032x}": [b]}, active=f"{2:032x}")
    env = fake_docker(tmp_path, {a[7:]: a, b[7:]: b}, in_use=[b])

    result = run(tmp_path, state, env, "--keep-attempts", "2")

    assert result.returncode == 0, result.stderr
    assert "prune_images_result=dry_run" in result.stdout
    assert removed(tmp_path) == []


def test_the_active_attempt_is_kept_even_when_it_is_not_among_the_newest(tmp_path: Path) -> None:
    a, b, c = image("a"), image("b"), image("c")
    attempts = {f"{1:032x}": [a], f"{2:032x}": [b], f"{3:032x}": [c]}
    state = make_state(tmp_path, attempts, active=f"{1:032x}")
    env = fake_docker(tmp_path, {a[7:]: a, b[7:]: b, c[7:]: c}, in_use=[c])

    result = run(tmp_path, state, env, "--execute", "--keep-attempts", "2")

    assert result.returncode == 0, result.stderr
    assert removed(tmp_path) == []  # a active, b and c recent


def test_nothing_is_removed_when_nothing_is_known_to_be_needed(tmp_path: Path) -> None:
    a = image("a")
    state = make_state(tmp_path, {f"{1:032x}": []}, active=f"{1:032x}")
    env = fake_docker(tmp_path, {a[7:]: a}, in_use=[])

    result = run(tmp_path, state, env, "--execute", "--keep-attempts", "2")

    assert result.returncode == 2
    assert "nothing_protected" in result.stderr
    assert removed(tmp_path) == []


def test_keeping_fewer_than_two_attempts_is_refused(tmp_path: Path) -> None:
    state = make_state(tmp_path, {f"{1:032x}": [image("a")]}, active=f"{1:032x}")
    env = fake_docker(tmp_path, {}, in_use=[])

    result = run(tmp_path, state, env, "--execute", "--keep-attempts", "1")

    assert result.returncode == 2


RUNTIME = Path(__file__).resolve().parents[2] / "infra/scripts/cd-remote-runtime.sh"


def test_the_deploy_prunes_after_its_own_backup_and_never_fails_because_of_it() -> None:
    text = RUNTIME.read_text(encoding="utf-8")
    backup = text.index("run_step backup backup_rec_stack")
    reference = text.index('backup_reference="$(printf', backup)
    backups = text.index("prune_old_backups >", backup)
    images = text.index("prune_old_release_images >", backup)

    assert backup < reference < backups < images
    assert "--execute --keep-last 3" in text
    assert "prune-retained-images.py --execute --keep-attempts 5" in text
    for call in ("prune_old_backups >", "prune_old_release_images >"):
        line = text[text.index(call):].splitlines()[0:3]
        assert any("||" in row and "release goes on" in row for row in line), call
