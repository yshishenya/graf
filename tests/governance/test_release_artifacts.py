"""Release retry contracts with synthetic files; never use Apple/Keychain credentials."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import plistlib
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    'release_artifacts', ROOT / 'apps/macos/Installer/Scripts/release-artifacts.py')
artifacts = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(artifacts)


def test_fingerprint_covers_bytes_modes_and_links(tmp_path):
    (tmp_path / 'file').write_text('one')
    original = artifacts.fingerprint(tmp_path)
    (tmp_path / 'file').write_text('two')
    assert artifacts.fingerprint(tmp_path) != original
    (tmp_path / 'file').write_text('one')
    assert artifacts.fingerprint(tmp_path) == original
    (tmp_path / 'file').chmod(0o755)
    assert artifacts.fingerprint(tmp_path) != original
    (tmp_path / 'link').symlink_to('file')
    linked = artifacts.fingerprint(tmp_path)
    (tmp_path / 'link').unlink()
    (tmp_path / 'link').symlink_to('other')
    assert artifacts.fingerprint(tmp_path) != linked
    os.mkfifo(tmp_path / 'pipe')
    with pytest.raises(ValueError, match='unsupported'):
        artifacts.fingerprint(tmp_path)


def test_stage_resume_is_read_only_and_binds_entire_output(tmp_path):
    stage = tmp_path / 'stage'
    stage.mkdir()
    (stage / 'app.zip').write_bytes(b'original signed bytes')
    (stage / 'proof.json').write_text('{"checkedAt":"original"}')
    identity = {'version': '2026.09.13.3', 'source': 'a' * 40}
    artifacts.save_stage(stage, identity)
    before = artifacts.fingerprint(stage)
    artifacts.check_stage(stage, identity)
    assert artifacts.fingerprint(stage) == before
    with pytest.raises(ValueError, match='identity'):
        artifacts.check_stage(stage, {**identity, 'source': 'b' * 40})
    (stage / 'app.zip').write_bytes(b'resigned')
    with pytest.raises(ValueError, match='output'):
        artifacts.check_stage(stage, identity)


def test_failed_fsync_never_acknowledges_completion(tmp_path, monkeypatch):
    state = tmp_path / 'state.json'
    calls = []
    real = os.fsync

    def fail_directory(fd):
        calls.append(fd)
        if len(calls) == 2:
            raise OSError('disk failure')
        real(fd)

    monkeypatch.setattr(artifacts.os, 'fsync', fail_directory)
    with pytest.raises(OSError):
        artifacts.atomic_json(state, {'status': 'submitting'})
    # Preserve an ambiguous intent even when directory acknowledgement failed.
    assert json.loads(state.read_text())['status'] == 'submitting'


def test_lock_refuses_second_owner_and_releases(tmp_path):
    lock = tmp_path / 'lock'
    with artifacts.locked(lock):
        with pytest.raises(ValueError, match='in progress'):
            with artifacts.locked(lock):
                pass
    assert not lock.exists()


def test_swift_cache_tracks_toolchain_not_source(tmp_path, monkeypatch):
    for name in ('Package.swift', 'Package.resolved'):
        (tmp_path / name).write_text(name)
    monkeypatch.setattr(artifacts, 'MACOS', tmp_path)
    version = ['toolchain1']
    monkeypatch.setattr(artifacts, 'command', lambda *args: version[0] + str(args))
    original = artifacts.swift_key()
    (tmp_path / 'New.swift').write_text('changed source')
    assert artifacts.swift_key() == original
    (tmp_path / 'Package.resolved').write_text('new lock')
    assert artifacts.swift_key() != original
    changed_lock = artifacts.swift_key()
    version[0] = 'toolchain2'
    assert artifacts.swift_key() != changed_lock


def test_actual_builder_calls_swift_on_cache_hit(tmp_path):
    macos = tmp_path / 'apps/macos'
    scripts = macos / 'Installer/Scripts'
    scripts.mkdir(parents=True)
    for name in ('build-local-installer.sh', 'release-artifacts.py', 'release-signing-common.sh'):
        shutil.copyfile(artifacts.SCRIPTS / name, scripts / name)
    for name in ('Package.swift', 'Package.resolved'):
        (macos / name).write_text(name)
    binaries = tmp_path / 'bin'
    binaries.mkdir()
    log = tmp_path / 'calls'
    for name, body in {
        'swift': f'if [ "$1" = --version ]; then echo Swift-test; else echo "$*" >> "{log}"; exit 1; fi',
        'xcrun': 'echo SDK-test',
        'DevToolsSecurity': 'echo disabled',
    }.items():
        path = binaries / name
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)
    environment = {**os.environ, 'PATH': f'{binaries}:{os.environ["PATH"]}', 'GRAF_VERSION': '2026.09.13.3',
                   'GRAF_INSTALLER_BUILD_DIR': str(tmp_path / 'package')}
    for _ in range(2):
        result = subprocess.run(['sh', str(scripts / 'build-local-installer.sh')], env=environment, capture_output=True)
        assert result.returncode != 0  # Deliberate compiler failure, no app is built/launched.
    calls = log.read_text().splitlines()
    assert len(calls) == 2 and calls[0] == calls[1]
    assert '/installer-cache/' in calls[0]
    assert not (macos / 'RecApp/.build/GRAF.app').exists()


def upload_fixture(tmp_path, monkeypatch):
    files = [tmp_path / name for name in ('app.zip', 'feed.xml', 'checksum', 'proof')]
    for path in files:
        path.write_text(path.name)
    release = {'repository': 'owner/repo', 'tag': 'v1', 'source': 'a' * 40, 'id': 1, 'draft': True}
    rows, calls = [], []
    context = {'releases': {'candidate': release}, 'inputs': []}
    monkeypatch.setattr(artifacts, 'release_snapshot', lambda *args: (dict(release), rows))

    def add(path):
        content = artifacts.regular(path)
        rows.append({'id': len(rows) + 1, 'state': 'uploaded', 'name': path.name,
                     'size': content['size'], 'digest': 'sha256:' + content['sha256']})

    def upload(*args):
        assert args[:5] == ('gh', '--repo', 'owner/repo', 'release', 'upload')
        assert '--clobber' not in args
        calls.append(args)
        add(Path(args[-1]))
        if len(calls) == 1:
            raise ValueError('interrupted upload response')
        return ''

    monkeypatch.setattr(artifacts, 'command', upload)
    return files, context, rows, calls, add


def test_upload_all_assets_preflight_and_resume(tmp_path, monkeypatch):
    files, context, rows, calls, add = upload_fixture(tmp_path, monkeypatch)
    add(files[-1])
    rows[0]['digest'] = 'sha256:' + '0' * 64
    with pytest.raises(ValueError, match='conflict'):
        artifacts.upload_missing(context, files)
    assert not calls
    rows.clear()
    add(files[-1])
    artifacts.upload_missing(context, files)
    assert len(calls) == 3
    artifacts.upload_missing(context, files)
    assert len(calls) == 3
    rows.append(dict(rows[0]))
    with pytest.raises(ValueError, match='duplicate'):
        artifacts.upload_missing(context, files)


def test_remote_without_digest_downloads_and_compares(tmp_path, monkeypatch):
    local = tmp_path / 'local'
    local.write_bytes(b'signed')
    asset = {'id': 1, 'state': 'uploaded', 'name': 'local', 'size': 6, 'digest': None}
    monkeypatch.setattr(artifacts, 'download_asset', lambda repo, row, output: Path(output).write_bytes(b'signed'))
    assert artifacts.remote_matches('owner/repo', asset, local)
    monkeypatch.setattr(artifacts, 'download_asset', lambda repo, row, output: Path(output).write_bytes(b'change'))
    assert not artifacts.remote_matches('owner/repo', asset, local)


def test_cached_input_identity_and_corruption_block(tmp_path, monkeypatch):
    asset = {'id': 1, 'state': 'uploaded', 'name': 'input.zip', 'size': 6, 'digest': None}
    release = {'tag': 'v1'}
    calls = []

    def download(repo, row, output):
        calls.append(row['id'])
        Path(output).write_bytes(b'signed')

    monkeypatch.setattr(artifacts, 'download_asset', download)
    path = artifacts.cached_asset('owner/repo', release, asset, tmp_path)
    assert artifacts.cached_asset('owner/repo', release, asset, tmp_path) == path
    assert calls == [1]
    with pytest.raises(ValueError, match='cached input'):
        artifacts.cached_asset('owner/repo', release, {**asset, 'id': 2}, tmp_path)
    path.write_bytes(b'broken')
    with pytest.raises(ValueError, match='cached input'):
        artifacts.cached_asset('owner/repo', release, asset, tmp_path)
    assert calls == [1]


def test_cached_input_retries_interrupted_record_without_remote_digest(tmp_path, monkeypatch):
    asset = {'id': 1, 'state': 'uploaded', 'name': 'input.zip', 'size': 6, 'digest': None}
    release = {'tag': 'v1'}
    calls = []

    def download(repo, row, output):
        calls.append(row['id'])
        Path(output).write_bytes(b'signed')

    original_atomic = artifacts.atomic_json

    def interrupted(record, value):
        assert record.with_suffix('.asset').read_bytes() == b'signed'
        raise OSError('interrupted before record write')

    monkeypatch.setattr(artifacts, 'download_asset', download)
    monkeypatch.setattr(artifacts, 'atomic_json', interrupted)
    with pytest.raises(OSError, match='interrupted before record'):
        artifacts.cached_asset('owner/repo', release, asset, tmp_path)
    path = next(tmp_path.glob('*.asset'))
    record = path.with_suffix('.json')
    assert not record.exists()
    # Equal size cannot establish the identity of an unrecorded local file.
    path.write_bytes(b'broken')
    monkeypatch.setattr(artifacts, 'atomic_json', original_atomic)
    assert artifacts.cached_asset('owner/repo', release, asset, tmp_path) == path
    assert path.read_bytes() == b'signed'
    assert artifacts.read_json(record) == {
        'identity': {'release': release, 'asset': artifacts.asset_identity(asset)},
        'content': artifacts.regular(path),
    }
    assert artifacts.cached_asset('owner/repo', release, asset, tmp_path) == path
    assert calls == [1, 1]


@pytest.mark.parametrize('failure', ['download', 'size', 'remote_digest', 'pinned_digest'])
def test_cached_input_failed_recovery_preserves_orphan(tmp_path, monkeypatch, failure):
    asset = {'id': 1, 'state': 'uploaded', 'name': 'input.zip', 'size': 6, 'digest': None}
    release = {'tag': 'v1'}
    path = tmp_path / (artifacts.digest(['owner/repo', 'v1', 'input.zip']) + '.asset')
    path.write_bytes(b'orphan')
    expected = '0' * 64 if failure == 'pinned_digest' else None
    if failure == 'remote_digest':
        asset['digest'] = 'sha256:' + '0' * 64
    calls = []

    def download(repo, row, output):
        calls.append(row['id'])
        Path(output).write_bytes(b'short' if failure == 'size' else b'signed')
        if failure == 'download':
            raise ValueError('synthetic download failure')

    monkeypatch.setattr(artifacts, 'download_asset', download)
    with pytest.raises(ValueError, match='download failure|size differs|digest differs'):
        artifacts.cached_asset('owner/repo', release, asset, tmp_path, expected)
    assert calls == [1]
    assert path.read_bytes() == b'orphan'
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize('invalid', [
    'asset_symlink', 'asset_dangling', 'record_symlink', 'record_dangling',
    'malformed_record', 'invalid_record', 'record_without_asset', 'orphan_directory',
])
def test_cached_input_invalid_state_never_downloads(tmp_path, monkeypatch, invalid):
    asset = {'id': 1, 'state': 'uploaded', 'name': 'input.zip', 'size': 6, 'digest': None}
    release = {'tag': 'v1'}
    monkeypatch.setattr(artifacts, 'download_asset', lambda repo, row, output: Path(output).write_bytes(b'signed'))
    path = artifacts.cached_asset('owner/repo', release, asset, tmp_path)
    record = path.with_suffix('.json')
    if invalid.startswith(('asset_', 'record_')) and invalid.endswith(('symlink', 'dangling')):
        selected = path if invalid.startswith('asset_') else record
        selected.unlink()
        target = tmp_path / 'target'
        if invalid.endswith('symlink'):
            target.write_bytes(b'untouched')
        selected.symlink_to(target)
    elif invalid == 'malformed_record':
        record.write_text('{')
    elif invalid == 'invalid_record':
        record.write_text('{}')
    elif invalid == 'record_without_asset':
        path.unlink()
    else:
        record.unlink()
        path.unlink()
        path.mkdir()
    before = artifacts.fingerprint(tmp_path)

    def forbidden_download(*args):
        pytest.fail('invalid cache must not trigger a download')

    monkeypatch.setattr(artifacts, 'download_asset', forbidden_download)
    with pytest.raises((ValueError, FileNotFoundError)):
        artifacts.cached_asset('owner/repo', release, asset, tmp_path)
    assert artifacts.fingerprint(tmp_path) == before


def notary_fixture(tmp_path, monkeypatch):
    for kind in ('zip', 'pkg'):
        (tmp_path / f'submitted.{kind}').write_text(kind)
    state = {'inputs': {kind: artifacts.regular(tmp_path / f'submitted.{kind}') for kind in ('zip', 'pkg')}, 'jobs': {}}
    artifacts.atomic_json(tmp_path / 'requests.json', state)
    calls = []
    ids = {kind: f'00000000-0000-0000-0000-00000000000{i}' for i, kind in enumerate(('zip', 'pkg'), 1)}

    def apple(*args):
        calls.append(args)
        action = args[2]
        current = artifacts.read_json(tmp_path / 'requests.json')
        if action == 'submit':
            kind = Path(args[3]).suffix[1:]
            assert current['jobs'][kind] == {'status': 'submitting'}
            return json.dumps({'id': ids[kind]})
        assert len(current['jobs']) == 2
        assert all(job.get('id') for job in current['jobs'].values())
        return json.dumps({'id': args[3], 'status': 'Accepted'})

    monkeypatch.setattr(artifacts, 'command', apple)
    return state, calls, ids, apple


def test_notary_submits_both_before_wait_and_never_resubmits(tmp_path, monkeypatch):
    _, calls, _, apple = notary_fixture(tmp_path, monkeypatch)
    def interrupted(*args):
        if args[2] == 'info':
            raise ValueError('network failed after both durable IDs')
        return apple(*args)
    monkeypatch.setattr(artifacts, 'command', interrupted)
    with pytest.raises(ValueError):
        artifacts.notarize_jobs(tmp_path, 'fixture-profile', {})
    assert [c[2] for c in calls] == ['submit', 'submit']
    monkeypatch.setattr(artifacts, 'command', apple)
    result = artifacts.notarize_jobs(tmp_path, 'fixture-profile', {})
    assert all(job['status'] == 'Accepted' for job in result['jobs'].values())
    artifacts.notarize_jobs(tmp_path, 'fixture-profile', {})
    assert [c[2] for c in calls] == ['submit', 'submit', 'info', 'info']


def test_ambiguous_notary_requires_digest_bound_recovery(tmp_path, monkeypatch):
    state, calls, ids, apple = notary_fixture(tmp_path, monkeypatch)
    state['jobs']['zip'] = {'status': 'submitting'}
    artifacts.atomic_json(tmp_path / 'requests.json', state)
    with pytest.raises(ValueError, match='ambiguous'):
        artifacts.notarize_jobs(tmp_path, 'fixture-profile', {})
    assert calls == []
    monkeypatch.setattr(artifacts, 'command', lambda *args: json.dumps({'jobId': ids['zip'], 'sha256': '0' * 64}))
    with pytest.raises(ValueError, match='digest'):
        artifacts.notarize_jobs(tmp_path, 'fixture-profile', {'zip': ids['zip']})
    def recovered(*args):
        if args[2] == 'log':
            return json.dumps({'jobId': ids['zip'], 'sha256': state['inputs']['zip']['sha256']})
        return apple(*args)
    monkeypatch.setattr(artifacts, 'command', recovered)
    artifacts.notarize_jobs(tmp_path, 'fixture-profile', {'zip': ids['zip']})
    assert [c[3].suffix for c in calls if c[2] == 'submit'] == ['.pkg']


@pytest.mark.parametrize('status', ['Invalid', 'Rejected', 'In Progress', None])
def test_notary_nonaccepted_never_passes(tmp_path, monkeypatch, status):
    clock = iter((0, 2701))
    monkeypatch.setattr(artifacts.time, 'monotonic', lambda: next(clock))
    _, _, _, apple = notary_fixture(tmp_path, monkeypatch)
    def rejected(*args):
        if args[2] == 'submit':
            return apple(*args)
        return json.dumps({'id': args[3], 'status': status})
    monkeypatch.setattr(artifacts, 'command', rejected)
    with pytest.raises(ValueError, match='not accepted'):
        artifacts.notarize_jobs(tmp_path, 'fixture-profile', {})
    assert all(job['status'] == 'submitted' for job in artifacts.read_json(tmp_path / 'requests.json')['jobs'].values())


def test_notary_polling_tracks_both_requests_without_long_wait(tmp_path, monkeypatch):
    _, calls, _, apple = notary_fixture(tmp_path, monkeypatch)
    pending = [True]
    def respond(*args):
        if args[2] == 'info' and pending[0]:
            return json.dumps({'id': args[3], 'status': 'In Progress'})
        return apple(*args)
    monkeypatch.setattr(artifacts, 'command', respond)
    monkeypatch.setattr(artifacts.time, 'sleep', lambda seconds: pending.__setitem__(0, False))
    result = artifacts.notarize_jobs(tmp_path, 'fixture-profile', {})
    assert {job['status'] for job in result['jobs'].values()} == {'Accepted'}
    assert [c[2] for c in calls] == ['submit', 'submit', 'info', 'info']


def test_notary_final_resume_preserves_submitted_bytes_after_failed_sync(tmp_path, monkeypatch, capsys):
    app = tmp_path / 'GRAF.app'
    app.mkdir()
    (app / 'signed-code').write_text('original')
    pkg = tmp_path / 'GRAF.pkg'
    pkg.write_text('original-package')
    version, source = '2026.09.13.3', 'a' * 40
    receipt = {'schema': 1, 'source': source, 'tag': 'v' + version, 'version': version,
               'app': artifacts.fingerprint(app), 'pkg': artifacts.regular(pkg)}
    artifacts.atomic_json(str(pkg) + '.build.json', receipt)
    monkeypatch.setattr(artifacts, 'STATE', tmp_path / 'state')
    monkeypatch.setattr(artifacts, 'clean_source', lambda expected=None: source)
    monkeypatch.setattr(artifacts, 'validate_signed_build', lambda *args: None)
    calls = []
    def platform(*args):
        calls.append(args)
        if args[0] == 'ditto':
            if '-c' in args:
                Path(args[-1]).write_text(json.dumps(artifacts.fingerprint(args[-2])))
            else:
                shutil.copytree(args[1], args[2])
        elif args[:3] == ('xcrun', 'stapler', 'staple'):
            path = Path(args[-1])
            if path.is_dir():
                (path / 'ticket').write_text('Accepted')
            else:
                path.write_text(path.read_text() + '-ticket')
        elif args[:3] == ('xcrun', 'notarytool', 'submit'):
            kind = Path(args[3]).suffix
            return json.dumps({'id': '00000000-0000-0000-0000-00000000000' + ('1' if kind == '.zip' else '2')})
        elif args[:3] == ('xcrun', 'notarytool', 'info'):
            return json.dumps({'id': args[3], 'status': 'Accepted'})
        return ''
    monkeypatch.setattr(artifacts, 'command', platform)
    directory = artifacts.STATE / 'notary' / f'{version}-{source}'
    final = directory / 'final'
    sync = artifacts.sync_dir
    failed = []
    def fail_once(path):
        if Path(path) == directory and final.exists() and not failed:
            failed.append(True)
            raise OSError('directory fsync failed')
        sync(path)
    monkeypatch.setattr(artifacts, 'sync_dir', fail_once)
    args = SimpleNamespace(app=app, pkg=pkg, profile='fixture-profile', recover=[])
    with pytest.raises(OSError, match='fsync'):
        artifacts.notarize(args)
    assert 'notary=Accepted final=' not in capsys.readouterr().out
    originals = artifacts.fingerprint(directory / 'GRAF.app'), artifacts.regular(directory / 'submitted.pkg')
    completed = artifacts.fingerprint(final)
    mutation_calls = [c for c in calls if c[0] == 'ditto' or c[:3] in
                      (('xcrun', 'notarytool', 'submit'), ('xcrun', 'stapler', 'staple'))]
    artifacts.notarize(args)
    assert 'notary=Accepted final=' in capsys.readouterr().out
    assert artifacts.fingerprint(final) == completed
    assert originals == (artifacts.fingerprint(directory / 'GRAF.app'), artifacts.regular(directory / 'submitted.pkg'))
    assert originals[0] == receipt['app']
    assert artifacts.fingerprint(final / 'GRAF.app') != receipt['app']
    assert mutation_calls == [c for c in calls if c[0] == 'ditto' or c[:3] in
                              (('xcrun', 'notarytool', 'submit'), ('xcrun', 'stapler', 'staple'))]
    (final / 'GRAF.app/ticket').write_text('changed')
    with pytest.raises(ValueError, match='output'):
        artifacts.notarize(args)


@pytest.mark.skipif(sys.platform != 'darwin', reason='actual macOS shell/plutil staging contract')
def test_actual_prepare_resume_never_rearchives_or_resigns(tmp_path):
    macos = tmp_path / 'apps/macos'
    scripts = macos / 'Installer/Scripts'
    scripts.mkdir(parents=True)
    for name in ('prepare-app-update.sh', 'release-artifacts.py', 'release-signing-common.sh',
                 'sign-graf-app-update-local.sh', 'verify-release-signing-custody.sh',
                 'derive-sparkle-public-key.swift'):
        shutil.copy2(artifacts.SCRIPTS / name, scripts / name)
    manifest = artifacts.SCRIPTS.parent / 'UpdateSigningKey.json'
    shutil.copyfile(manifest, scripts.parent / manifest.name)
    key = json.loads(manifest.read_text())['publicKey']
    version, source = '2026.09.13.3', 'a' * 40
    notes = tmp_path / 'notes.md'
    notes.write_text('Проверка продолжения выпуска.')
    app, previous = tmp_path / 'candidate/GRAF.app', tmp_path / 'previous/GRAF.app'
    for bundle, number in ((app, version), (previous, '2026.09.13.2')):
        (bundle / 'Contents').mkdir(parents=True)
        (bundle / 'Contents/Info.plist').write_bytes(plistlib.dumps({
            'CFBundleVersion': number, 'SUPublicEDKey': key,
            'SUFeedURL': 'https://example.test/downloads/graf-appcast.xml'}))
    proof = tmp_path / 'attestation.json'
    proof.write_text(json.dumps({'schemaVersion': 1, 'keyId': json.loads(manifest.read_text())['keyId'],
        'trustGeneration': 1, 'channel': 'macos-keychain', 'state': 'ready',
        'checkedAt': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'releaseRef': 'v' + version, 'commit': source, 'workflow': 'verify-release-signing-custody-local',
        'evidenceId': '00000000-0000-4000-8000-000000000000'}))
    binaries = tmp_path / 'bin'
    sparkle = macos / '.build/artifacts/sparkle/Sparkle/bin'
    log = tmp_path / 'calls'
    stubs = {
        binaries / 'git': 'if [ "$1" = -C ]; then shift 2; fi\ncase "$1 $2" in\n'
            f'"rev-parse --show-toplevel") echo "{tmp_path}";;\n'
            f'"rev-parse "*) echo {source};;\n'
            f'"ls-remote "*) printf "{source}\\t%s\\n" "$3";;\n'
            '"status "*) ;;\n*) exit 9;;\nesac',
        binaries / 'ditto': 'echo archive >> "$GRAF_TEST_CALL_LOG"; printf zip > "${6}"',
        sparkle / 'generate_keys': f'echo keychain >> "$GRAF_TEST_CALL_LOG"; echo "{key}"',
        sparkle / 'sign_update': 'echo verify-signature >> "$GRAF_TEST_CALL_LOG"; test "${GRAF_TEST_BAD_SIGNATURE:-0}" = 0',
        sparkle / 'generate_appcast': 'echo sign >> "$GRAF_TEST_CALL_LOG"\nwhile [ "$1" != -o ]; do shift; done\n'
            f'printf \'<rss><channel><item><version>{version}</version><enclosure edSignature="fixture"/></item></channel></rss>\' > "$2"',
        macos / 'Scripts/validate-app-updates.sh': 'echo validate >> "$GRAF_TEST_CALL_LOG"\n'
            'test "$GRAF_REQUIRE_PUBLIC_UPDATE_TRUST" = 1 && test "${GRAF_TEST_BAD_TRUST:-0}" = 0',
        macos / 'Scripts/validate-packaged-app-launch.sh': 'exit 0',
    }
    for path, body in stubs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)
    environment = {**os.environ, 'PATH': f'{binaries}:{os.environ["PATH"]}', 'GRAF_TEST_CALL_LOG': str(log),
        'GRAF_VERSION': version, 'GRAF_UPDATE_APP_BUNDLE': str(app), 'GRAF_PREVIOUS_APP_BUNDLE': str(previous),
        'GRAF_UPDATE_RELEASE_NOTES': str(notes), 'GRAF_UPDATE_DOWNLOAD_BASE_URL': 'https://example.test/downloads',
        'GRAF_REQUIRE_RELEASE_PROVENANCE': '1', 'GRAF_RELEASE_SIGNING_MODE': 'keychain',
        'GRAF_RELEASE_SIGNING_KEYCHAIN_ATTESTATION': str(proof)}
    def run(*args, **extra):
        return subprocess.run(['sh', str(scripts / 'prepare-app-update.sh'), *args],
                              env={**environment, **extra}, capture_output=True, text=True)
    helper = scripts / 'release-artifacts.py'
    helper.write_text(helper.read_text().replace(
        'def sync_dir(path):\n',
        'def sync_dir(path):\n'
        '    if Path(path).resolve() == STATE.resolve() and (STATE / "updates").exists():\n'
        '        with (STATE / "parent-sync-attempts").open("a") as log:\n'
        '            log.write("attempt\\n")\n'
        '        if os.environ.get("GRAF_TEST_FAIL_PARENT") == "1":\n'
        '            raise OSError("synthetic parent fsync failure")\n'))
    missing = run('--verify-only')
    assert missing.returncode and 'verification cannot create' in missing.stderr
    stage = macos / '.build/updates'
    result = run(GRAF_TEST_FAIL_PARENT='1')
    assert result.returncode and 'synthetic parent fsync failure' in result.stderr
    before = artifacts.fingerprint(stage)
    result = run(GRAF_TEST_FAIL_PARENT='1')
    assert result.returncode and 'synthetic parent fsync failure' in result.stderr
    assert (stage.parent / 'parent-sync-attempts').read_text().splitlines() == ['attempt'] * 2
    assert artifacts.fingerprint(stage) == before
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert artifacts.fingerprint(stage) == before
    for args in ((), ('--verify-only',)):
        result = run(*args)
        assert result.returncode == 0, result.stdout + result.stderr
        assert artifacts.fingerprint(stage) == before
    calls = log.read_text().splitlines()
    assert calls.count('archive') == calls.count('sign') == 1
    assert calls.count('keychain') == 6
    for key_name in ('GRAF_TEST_BAD_TRUST', 'GRAF_TEST_BAD_SIGNATURE'):
        result = run(**{key_name: '1'})
        assert result.returncode != 0
        assert artifacts.fingerprint(stage) == before
    notes.write_text('Другие примечания.')
    result = run()
    assert result.returncode and 'identity differs' in result.stderr
    assert artifacts.fingerprint(stage) == before
    assert log.read_text().splitlines().count('archive') == 1


@pytest.mark.parametrize('failure', [None, 'public', 'startup', 'changed-output'])
def test_direct_upload_keeps_existing_public_gates(tmp_path, monkeypatch, failure):
    version, source = '2026.09.13.3', 'a' * 40
    monkeypatch.setattr(artifacts, 'STATE', tmp_path)
    monkeypatch.setattr(artifacts, 'clean_source', lambda expected=None: source)
    stage = tmp_path / 'updates'
    stage.mkdir()
    files = [stage / name for name in (f'GRAF-{version}.zip', 'graf-appcast.xml',
             f'GRAF-{version}.sha256', f'GRAF-{version}-signing-attestation.json')]
    for path in files:
        if path.name == 'graf-appcast.xml':
            path.write_text(
                f'<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">'
                f'<channel><item><sparkle:version>{version}</sparkle:version>'
                f'<enclosure url="https://example.test/GRAF-{version}.zip" length="1" sparkle:edSignature="sig"/>'
                f'</item></channel></rss>'
            )
        else:
            path.write_text(path.name)
    app = tmp_path / 'GRAF.app'
    (app / 'Contents').mkdir(parents=True)
    (app / 'Contents/Info.plist').write_bytes(plistlib.dumps({'SUFeedURL': 'https://example.test/graf-appcast.xml'}))
    context = tmp_path / 'context.json'
    context.write_text(json.dumps({'releases': {'candidate': {
        'repository': 'owner/repo', 'tag': 'v' + version, 'source': source, 'draft': True}}}))
    identity = {'inputs': 'bound by real stage hashes'}
    monkeypatch.setattr(artifacts, 'stage_identity', lambda args: identity)
    artifacts.save_stage(stage, identity)
    calls = []
    def checked(*args):
        calls.append(args)
        if args[:4] == ('git', 'remote', 'get-url', 'origin'):
            return 'git@github.com:owner/repo.git'
        if args[0] == 'env':
            assert args[-1] == '--verify-only'
            assert 'GRAF_REQUIRE_PUBLIC_UPDATE_TRUST=1' in args
            assert 'GRAF_REQUIRE_RELEASE_PROVENANCE=1' in args
            assert 'GRAF_RELEASE_SIGNING_MODE=keychain' in args
            if failure == 'public':
                raise ValueError('public trust rejected')
            if failure == 'changed-output':
                files[0].write_text('replaced during validation')
        elif failure == 'startup':
            raise ValueError('startup rejected')
        return ''
    monkeypatch.setattr(artifacts, 'command', checked)
    uploads = []
    monkeypatch.setattr(artifacts, 'upload_missing', lambda context, files: uploads.append(files))
    args = SimpleNamespace(context=context, app=app, previous=app, notes=context, files=files)
    if failure:
        with pytest.raises(ValueError):
            artifacts.upload_prepared(args)
        assert not uploads
    else:
        artifacts.upload_prepared(args)
        assert uploads == [files]
        assert [c[-1] for c in calls if str(c[0]).endswith('validate-packaged-app-launch.sh')] == ['arm64', 'x86_64']


def test_two_phase_notarize_submits_only_the_requested_kind(tmp_path, monkeypatch, capsys):
    """The app is stapled before packaging, so each phase submits one artifact."""
    app = tmp_path / 'GRAF.app'
    app.mkdir()
    (app / 'signed-code').write_text('original')
    pkg = tmp_path / 'GRAF.pkg'
    pkg.write_text('original-package')
    version, source = '2026.11.22.1', 'b' * 40
    receipt = {'schema': 1, 'source': source, 'tag': 'v' + version, 'version': version,
               'app': artifacts.fingerprint(app), 'pkg': artifacts.regular(pkg)}
    artifacts.atomic_json(str(pkg) + '.build.json', receipt)
    monkeypatch.setattr(artifacts, 'STATE', tmp_path / 'state')
    monkeypatch.setattr(artifacts, 'clean_source', lambda expected=None: source)
    monkeypatch.setattr(artifacts, 'validate_signed_build', lambda *args: None)
    submitted = []

    def platform(*args):
        if args[0] == 'ditto':
            if '-c' in args:
                Path(args[-1]).write_text('archive')
            else:
                shutil.copytree(args[1], args[2])
        elif args[:3] == ('xcrun', 'notarytool', 'submit'):
            submitted.append(Path(args[3]).suffix)
            return json.dumps({'id': '00000000-0000-0000-0000-000000000011'})
        elif args[:3] == ('xcrun', 'notarytool', 'info'):
            return json.dumps({'id': args[3], 'status': 'Accepted'})
        return ''

    monkeypatch.setattr(artifacts, 'command', platform)

    artifacts.notarize(SimpleNamespace(app=app, pkg=pkg, profile='p', recover=[], kinds='zip'))
    app_dir = artifacts.STATE / 'notary' / f'{version}-{source}-app'
    assert submitted == ['.zip']
    assert (app_dir / 'final/GRAF.app').is_dir()
    assert (app_dir / 'final' / f'GRAF-{version}-candidate.zip').is_file()
    assert not (app_dir / 'final' / f'GRAF-{version}.pkg').exists()

    # The package phase binds the already stapled app, exactly like the real flow.
    stapled_app = app_dir / 'final/GRAF.app'
    second = dict(receipt, app=artifacts.fingerprint(stapled_app))
    artifacts.atomic_json(str(pkg) + '.build.json', second)
    submitted.clear()
    artifacts.notarize(SimpleNamespace(app=stapled_app, pkg=pkg, profile='p', recover=[], kinds='pkg'))
    pkg_dir = artifacts.STATE / 'notary' / f'{version}-{source}-pkg'
    assert submitted == ['.pkg']
    assert (pkg_dir / 'final' / f'GRAF-{version}.pkg').is_file()
    assert not (pkg_dir / 'final/GRAF.app').exists()

    # The publication phase reads one directory, so the verified package is
    # adopted next to the app without touching the recorded stage identity.
    artifacts.adopt_pkg(SimpleNamespace(final=app_dir / 'final',
                                       pkg=pkg_dir / 'final' / f'GRAF-{version}.pkg',
                                       receipt=pkg_dir / 'build.json', pkg_stage=pkg_dir))
    assert (app_dir / 'final' / f'GRAF-{version}.pkg').is_file()
    prepared = json.loads((app_dir / 'final/.prepared.json').read_text())
    assert f'GRAF-{version}.pkg' in prepared['outputs']
    assert 'notary=Accepted' in capsys.readouterr().out


def _adoption_fixture(tmp_path, monkeypatch):
    final = tmp_path / 'final'
    final.mkdir()
    (final / 'GRAF.app').mkdir()
    (final / 'GRAF.app/marker').write_text('app')
    (final / 'GRAF-2026.11.22.1-candidate.zip').write_text('archive')
    artifacts.save_stage(final, {'build': {'version': '2026.11.22.1'}, 'requests': {}})
    submitted = tmp_path / 'submitted.pkg'
    submitted.write_text('notarized')
    stage = tmp_path / 'stage'
    (stage / 'final').mkdir(parents=True)
    stapled = stage / 'final/GRAF-2026.11.22.1.pkg'
    stapled.write_text('notarized-stapled')
    artifacts.atomic_json(stage / 'final/.prepared.json',
                          {'schema': 1, 'identity': {}, 'outputs': {'GRAF-2026.11.22.1.pkg': artifacts.regular(stapled)}})
    artifacts.atomic_json(stage / 'requests.json',
                          {'inputs': {'pkg': artifacts.regular(submitted)}, 'jobs': {}})
    receipt = {'schema': 1, 'version': '2026.11.22.1',
               'app': {'mode': 493, 'tree': 'staple-changed'}, 'pkg': artifacts.regular(submitted)}
    artifacts.atomic_json(tmp_path / 'receipt.json', receipt)
    monkeypatch.setattr(artifacts, 'command', lambda *args: '')
    return final, stapled, SimpleNamespace(final=final, pkg=stapled,
                                           receipt=tmp_path / 'receipt.json', pkg_stage=stage)


def test_adopt_pkg_refuses_a_changed_retained_artifact(tmp_path, monkeypatch):
    """Adoption may add the package but never accept a changed app or archive."""
    final, _stapled, args = _adoption_fixture(tmp_path, monkeypatch)
    (final / 'GRAF-2026.11.22.1-candidate.zip').write_text('tampered')
    with pytest.raises(ValueError, match='prepared release output'):
        artifacts.adopt_pkg(args)


def test_adopt_pkg_refuses_bytes_that_differ_from_the_stage(tmp_path, monkeypatch):
    """Adoption may only accept the exact package its notarization recorded."""
    _final, stapled, args = _adoption_fixture(tmp_path, monkeypatch)
    stapled.write_text('swapped')
    with pytest.raises(ValueError, match='does not match the output recorded'):
        artifacts.adopt_pkg(args)


def test_direct_upload_includes_verified_appcast_deltas(tmp_path, monkeypatch):
    version, prev = '2026.12.21.8', '2026.12.21.7'
    source = 'c' * 40
    monkeypatch.setattr(artifacts, 'STATE', tmp_path)
    monkeypatch.setattr(artifacts, 'clean_source', lambda expected=None: source)
    stage = tmp_path / 'updates'
    stage.mkdir()
    delta_name = f'GRAF{version}-{prev}.delta'
    delta_path = stage / delta_name
    delta_path.write_bytes(b'binary-delta-bytes')
    appcast_xml = (
        '<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">'
        f'<channel><item><sparkle:version>{version}</sparkle:version>'
        f'<enclosure url="https://example.test/GRAF-{version}.zip" length="1" sparkle:edSignature="sig"/>'
        '<sparkle:deltas>'
        f'<enclosure url="https://example.test/{delta_name}" sparkle:deltaFrom="{prev}" '
        f'length="{len(delta_path.read_bytes())}" sparkle:edSignature="delta-sig"/>'
        '</sparkle:deltas></item></channel></rss>'
    )
    files = [stage / name for name in (f'GRAF-{version}.zip', 'graf-appcast.xml',
             f'GRAF-{version}.sha256', f'GRAF-{version}-signing-attestation.json')]
    for path in files:
        path.write_text(appcast_xml if path.name == 'graf-appcast.xml' else path.name)
    app = tmp_path / 'GRAF.app'
    (app / 'Contents').mkdir(parents=True)
    (app / 'Contents/Info.plist').write_bytes(plistlib.dumps({'SUFeedURL': 'https://example.test/graf-appcast.xml'}))
    context = tmp_path / 'context.json'
    context.write_text(json.dumps({'releases': {'candidate': {
        'repository': 'owner/repo', 'tag': 'v' + version, 'source': source, 'draft': True}}}))
    identity = {'inputs': 'bound'}
    monkeypatch.setattr(artifacts, 'stage_identity', lambda args: identity)
    artifacts.save_stage(stage, identity)
    monkeypatch.setattr(artifacts, 'command', lambda *args: 'git@github.com:owner/repo.git'
                        if args[:4] == ('git', 'remote', 'get-url', 'origin') else '')
    uploads = []
    monkeypatch.setattr(artifacts, 'upload_missing', lambda _ctx, items: uploads.append(list(items)))
    args = SimpleNamespace(context=context, app=app, previous=app, notes=context, files=files)
    artifacts.upload_prepared(args)
    assert uploads == [[*files, delta_path]]

    # Tampered delta size must fail closed before upload.
    delta_path.write_bytes(b'x')
    artifacts.save_stage(stage, identity)
    uploads.clear()
    with pytest.raises(ValueError, match='size differs from appcast'):
        artifacts.upload_prepared(args)
    assert not uploads


def test_adopt_pkg_retries_after_an_unrecorded_copy(tmp_path, monkeypatch):
    """A repeated adoption must finish an interrupted one instead of failing."""
    final, stapled, args = _adoption_fixture(tmp_path, monkeypatch)
    artifacts.adopt_pkg(args)
    prepared = json.loads((final / '.prepared.json').read_text())
    prepared['outputs'].pop('GRAF-2026.11.22.1.pkg')
    (final / '.prepared.json').write_text(json.dumps(prepared))
    artifacts.adopt_pkg(args)
    assert json.loads((final / '.prepared.json').read_text())['outputs']['GRAF-2026.11.22.1.pkg'] == artifacts.regular(stapled)
