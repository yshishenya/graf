"""Ready-candidate snapshot: a deploy refuses every moved or aged input."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('release_candidate_state', ROOT / 'scripts/release_candidate_state.py')
STATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STATE)

SOURCE = 'a' * 40


def records(tmp_path: Path) -> dict[str, Path]:
    candidate = tmp_path / 'candidate.json'
    candidate.write_text(json.dumps({'candidate_id': 'rc-1', 'source_sha': SOURCE}), encoding='utf-8')
    decision = tmp_path / 'decision.json'
    decision.write_text(json.dumps({'candidate_id': 'rc-1', 'source_sha': SOURCE, 'status': 'go'}), encoding='utf-8')
    evidence = tmp_path / 'evidence.json'
    evidence.write_text(json.dumps({'candidate_id': 'rc-1', 'authoritative_full': True}), encoding='utf-8')
    return {'candidate': candidate, 'decision': decision, 'evidence': evidence}


def write(tmp_path: Path, paths: dict[str, Path], **extra: str) -> Path:
    output = tmp_path / 'ready.json'
    argv = ['--output', str(output), 'write', '--version', '2026.12.10.2', '--source-sha', SOURCE,
            '--candidate', str(paths['candidate']), '--decision', str(paths['decision']),
            '--evidence', str(paths['evidence'])]
    for key, value in extra.items():
        argv += [f'--{key.replace("_", "-")}', value]
    assert STATE.main(argv) == 0
    return output


def verify(output: Path, source_sha: str = SOURCE) -> int:
    return STATE.main(['--output', str(output), 'verify', '--version', '2026.12.10.2', '--source-sha', source_sha])


def test_fresh_snapshot_verifies(tmp_path: Path) -> None:
    paths = records(tmp_path)
    assert verify(write(tmp_path, paths)) == 0


def test_missing_snapshot_blocks(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        verify(tmp_path / 'absent.json')


def test_move_of_source_sha_blocks(tmp_path: Path) -> None:
    paths = records(tmp_path)
    output = write(tmp_path, paths)
    with pytest.raises(SystemExit):
        verify(output, source_sha='b' * 40)


@pytest.mark.parametrize('name', ['candidate', 'decision', 'evidence'])
def test_substituted_input_blocks(tmp_path: Path, name: str) -> None:
    paths = records(tmp_path)
    output = write(tmp_path, paths)
    paths[name].write_text(paths[name].read_text() + '\n', encoding='utf-8')
    with pytest.raises(SystemExit):
        verify(output)


@pytest.mark.parametrize('name', ['candidate', 'decision', 'evidence'])
def test_missing_input_blocks(tmp_path: Path, name: str) -> None:
    paths = records(tmp_path)
    output = write(tmp_path, paths)
    paths[name].unlink()
    with pytest.raises(SystemExit):
        verify(output)


def test_decision_without_go_blocks(tmp_path: Path) -> None:
    paths = records(tmp_path)
    paths['decision'].write_text(json.dumps({'source_sha': SOURCE, 'status': 'no-go'}), encoding='utf-8')
    with pytest.raises(SystemExit):
        write(tmp_path, paths)


def test_named_artifact_must_match(tmp_path: Path) -> None:
    paths = records(tmp_path)
    app = tmp_path / 'GRAF-candidate.zip'
    app.write_bytes(b'zip')
    output = write(tmp_path, paths, app_zip=str(app))
    app.write_bytes(b'other')
    argv = ['--output', str(output), 'verify', '--version', '2026.12.10.2', '--source-sha', SOURCE, '--app-zip', str(app)]
    with pytest.raises(SystemExit):
        STATE.main(argv)


def test_stale_snapshot_blocks(tmp_path: Path) -> None:
    paths = records(tmp_path)
    output = write(tmp_path, paths)
    data = json.loads(output.read_text())
    data['created_at'] = '2026-12-08T00:00:00Z'
    output.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(SystemExit):
        verify(output)


def test_ready_record_is_written_and_steps_named() -> None:
    script = (ROOT / 'scripts/release.sh').read_text(encoding='utf-8')
    assert 'release_candidate_state.py' in script
    assert '--skip-ready-snapshot' in script
    assert 'deploy:ready' in script


def test_ready_state_functions_are_defined_before_first_use() -> None:
    """Shell functions must exist when the decide step calls them.

    The first merged version defined them below the decide block, so a resumed
    run died with `record_ready_state: command not found` after creating the tag.
    """
    script = (ROOT / 'scripts/release.sh').read_text(encoding='utf-8')
    assert script.index('record_ready_state() {') < script.index('  record_ready_state\n')
    assert script.index('require_ready_state() {') < script.index('  require_ready_state\n')


def test_prepared_image_digests_are_recorded(tmp_path: Path) -> None:
    paths = records(tmp_path)
    digest = 'sha256:' + 'a' * 64
    output = write(tmp_path, paths, image=f'runtime={digest}')
    data = json.loads(output.read_text())
    assert data['images'] == {'runtime': digest}
    assert verify(output) == 0


def test_image_record_must_name_a_target_and_a_digest(tmp_path: Path) -> None:
    paths = records(tmp_path)
    for bad in ('runtime=latest', '=sha256:' + 'a' * 64, 'Runtime=sha256:' + 'a' * 64):
        with pytest.raises(SystemExit):
            write(tmp_path, paths, image=bad)


def test_snapshot_without_images_still_verifies(tmp_path: Path) -> None:
    paths = records(tmp_path)
    output = write(tmp_path, paths)
    assert json.loads(output.read_text())['images'] == {}
    assert verify(output) == 0


DRAFT_ZIP = 'sha256:' + '3' * 64
DRAFT_FEED = 'sha256:' + '4' * 64


def draft_snapshot(tmp_path: Path) -> Path:
    paths = records(tmp_path)
    output = tmp_path / 'ready.json'
    assert STATE.main(['--output', str(output), 'write', '--version', '2026.12.10.2', '--source-sha', SOURCE,
                       '--candidate', str(paths['candidate']), '--decision', str(paths['decision']),
                       '--evidence', str(paths['evidence']),
                       '--draft-asset', f'GRAF-2026.12.10.2.zip={DRAFT_ZIP}',
                       '--draft-asset', f'graf-appcast.xml={DRAFT_FEED}']) == 0
    return output


def verify_draft(output: Path, *assets: str) -> int:
    argv = ['--output', str(output), 'verify', '--version', '2026.12.10.2', '--source-sha', SOURCE]
    for asset in assets:
        argv += ['--draft-asset', asset]
    return STATE.main(argv)


def test_draft_assets_are_recorded_and_verified(tmp_path: Path) -> None:
    output = draft_snapshot(tmp_path)
    assert json.loads(output.read_text())['draft_assets'] == {
        'GRAF-2026.12.10.2.zip': DRAFT_ZIP, 'graf-appcast.xml': DRAFT_FEED}
    assert verify_draft(output, f'GRAF-2026.12.10.2.zip={DRAFT_ZIP}', f'graf-appcast.xml={DRAFT_FEED}') == 0


@pytest.mark.parametrize('live', [
    (),
    (f'GRAF-2026.12.10.2.zip={DRAFT_ZIP}',),
    (f'GRAF-2026.12.10.2.zip={DRAFT_ZIP}', f'graf-appcast.xml={DRAFT_ZIP}'),
    (f'GRAF-2026.12.10.2.zip={DRAFT_ZIP}', f'graf-appcast.xml={DRAFT_FEED}', f'extra.txt={DRAFT_FEED}'),
])
def test_a_missing_changed_or_extra_draft_file_blocks(tmp_path: Path, live: tuple[str, ...]) -> None:
    output = draft_snapshot(tmp_path)
    with pytest.raises(SystemExit):
        verify_draft(output, *live)


@pytest.mark.parametrize('value', ['no-digest', 'graf.zip=md5:1', '../x=' + DRAFT_ZIP])
def test_draft_asset_record_must_name_a_file_and_a_digest(value: str) -> None:
    with pytest.raises(SystemExit):
        STATE.draft_asset_record([value])


def test_a_local_signed_file_must_match_the_draft(tmp_path: Path) -> None:
    signed = tmp_path / 'graf-appcast.xml'
    signed.write_text('<rss/>\n')
    output = tmp_path / 'ready.json'
    paths = records(tmp_path)
    base = ['--output', str(output), 'write', '--version', '2026.12.10.2', '--source-sha', SOURCE,
            '--candidate', str(paths['candidate']), '--decision', str(paths['decision']),
            '--evidence', str(paths['evidence'])]
    with pytest.raises(SystemExit):
        STATE.main(base + ['--draft-asset', f'graf-appcast.xml={DRAFT_FEED}',
                           '--local-asset', f'graf-appcast.xml={signed}'])
    real = STATE.sha256(signed)
    assert STATE.main(base + ['--draft-asset', f'graf-appcast.xml={real}',
                              '--local-asset', f'graf-appcast.xml={signed}']) == 0
    signed.write_text('<rss>changed</rss>\n')
    with pytest.raises(SystemExit):
        STATE.main(['--output', str(output), 'verify', '--version', '2026.12.10.2', '--source-sha', SOURCE,
                    '--draft-asset', f'graf-appcast.xml={real}', '--local-asset', f'graf-appcast.xml={signed}'])


def test_server_only_check_defers_the_draft_to_the_driver(tmp_path: Path, capsys) -> None:
    output = draft_snapshot(tmp_path)
    assert STATE.main(['--output', str(output), 'verify', '--version', '2026.12.10.2', '--source-sha', SOURCE,
                       '--server-inputs-only']) == 0
    assert 'draft_assets=deferred_to_driver' in capsys.readouterr().out


def test_cd_remote_dry_run_accepts_a_snapshot_with_a_signed_draft(tmp_path: Path) -> None:
    # The deployment script re-checks the snapshot itself; a prepared draft must
    # not make every real deploy fail with ready_snapshot_invalid.
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    paths = records(tmp_path)
    for name in ('candidate', 'decision'):
        data = json.loads(paths[name].read_text())
        data['source_sha'] = head
        paths[name].write_text(json.dumps(data))
    output = tmp_path / 'ready.json'
    assert STATE.main(['--output', str(output), 'write', '--version', '2026.12.10.2', '--source-sha', head,
                       '--candidate', str(paths['candidate']), '--decision', str(paths['decision']),
                       '--evidence', str(paths['evidence']),
                       '--draft-asset', f'graf-appcast.xml={DRAFT_FEED}']) == 0
    proc = subprocess.run(
        ['bash', str(ROOT / 'infra/scripts/cd-remote.sh'), '--dry-run', '--branch', 'master',
         '--ready-snapshot', str(output), '--version', '2026.12.10.2'],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert 'reason=ready_snapshot_invalid' not in proc.stdout, (proc.stdout, proc.stderr)
    assert 'draft_assets=deferred_to_driver' in proc.stdout
    assert 'deploy_result=dry_run' in proc.stdout


def test_driver_prepares_images_and_hands_the_snapshot_to_the_deploy() -> None:
    driver = (ROOT / 'scripts/release.sh').read_text(encoding='utf-8')
    remote = (ROOT / 'infra/scripts/cd-remote.sh').read_text(encoding='utf-8')
    assert 'prepare_server_images() {' in driver
    assert driver.index('prepare_server_images() {') < driver.index('    prepare_server_images\n')
    assert 'cd-remote.sh --prepare-images --branch master' in driver
    assert '--skip-image-prepare' in driver
    assert '--ready-snapshot ".dev/release/ready-${version}.json" --version "$version"' in driver
    assert '--prepare-images' in remote and 'cache-images --source-sha' in remote
    assert 'cache-status --source-sha "$expected_sha" --expect "$expected_images"' in remote


def run_image_preparation(tmp_path: Path, remote_output: str, remote_status: int = 0) -> subprocess.CompletedProcess:
    """Run the driver's real prepare_server_images against a fake cd-remote."""
    driver = (ROOT / 'scripts/release.sh').read_text(encoding='utf-8')
    start = driver.index('prepare_server_images() {')
    function = driver[start:driver.index('\n}\n', start) + 3]
    remote = tmp_path / 'infra/scripts/cd-remote.sh'
    remote.parent.mkdir(parents=True)
    remote.write_text(f"#!/usr/bin/env bash\ncat <<'EOF'\n{remote_output}EOF\nexit {remote_status}\n", encoding='utf-8')
    remote.chmod(0o755)
    script = (
        'set -euo pipefail\nskip_image_prepare=false\nimage_args=()\n'
        + function
        + 'prepare_server_images\nprintf "args=%s\\n" "${image_args[*]}"\n'
    )
    return subprocess.run(['bash', '-c', script], cwd=tmp_path, capture_output=True, text=True, timeout=30)


RUNTIME = 'sha256:' + '1' * 64
MEDIA = 'sha256:' + '2' * 64


def test_image_preparation_accepts_both_release_images(tmp_path: Path) -> None:
    proc = run_image_preparation(
        tmp_path,
        f'prepare_images_result=pass\nrelease_image=runtime {RUNTIME}\n'
        f'release_image=media-runtime {MEDIA}\nimages_source=built\n',
    )
    assert proc.returncode == 0, proc.stderr
    assert 'release_images_prepared=2' in proc.stdout
    assert f'args=--image runtime={RUNTIME} --image media-runtime={MEDIA}' in proc.stdout


@pytest.mark.parametrize('lines', [
    f'release_image=runtime {RUNTIME}\n',
    f'release_image=runtime {RUNTIME}\nrelease_image=runtime {MEDIA}\n',
    '',
])
def test_image_preparation_refuses_an_incomplete_set(tmp_path: Path, lines: str) -> None:
    proc = run_image_preparation(tmp_path, 'prepare_images_result=pass\n' + lines)
    assert proc.returncode == 1
    assert 'неполный набор' in proc.stderr
    assert 'release_images_prepared=' not in proc.stdout


def test_image_preparation_stops_when_the_host_fails(tmp_path: Path) -> None:
    proc = run_image_preparation(
        tmp_path,
        f'release_image=runtime {RUNTIME}\nrelease_image=media-runtime {MEDIA}\n',
        remote_status=1,
    )
    assert proc.returncode == 1
    assert 'не удалось подготовить серверные образы' in proc.stderr


def test_cd_remote_refuses_a_missing_ready_snapshot(tmp_path: Path) -> None:
    proc = subprocess.run(
        ['bash', str(ROOT / 'infra/scripts/cd-remote.sh'), '--dry-run', '--branch', 'master',
         '--ready-snapshot', str(tmp_path / 'absent.json'), '--version', '2026.12.10.5'],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 1
    assert 'reason=ready_snapshot_invalid' in proc.stdout
    assert 'deploy_result=blocked' in proc.stdout
