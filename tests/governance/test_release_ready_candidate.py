"""Ready-candidate snapshot: a deploy refuses every moved or aged input."""
from __future__ import annotations

import importlib.util
import json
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
