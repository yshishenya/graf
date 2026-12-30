"""Proof by commit (F304): a release uses the full check of the exact master commit or nothing."""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), ROOT / 'scripts' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PROOF = load('release_sha_proof')
SHIP = load('ship')
SHA = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
OTHER = 'b' * 40
KEY = f'rc-sha-{SHA}'
RUN = 4242


def evidence(sha=SHA, **changes):
    value = {
        'run_id': f'github-full-{RUN}', 'lane': 'full', 'requested_sha': sha,
        'observed_sha_start': sha, 'observed_sha_end': sha, 'status': 'passed',
        'started_at': '2026-12-11T00:00:00Z', 'finished_at': '2026-12-11T00:15:00Z',
        'commands': ['release-full'], 'artifact_digests': {'full-log': 'sha256:' + 'c' * 64},
        'skipped_gates': [], 'scope': 'frozen release candidate', 'candidate_id': f'rc-sha-{sha}',
        'authoritative_full': True, 'component_shas': {'server': sha, 'macos': sha},
    }
    value.update(changes)
    return value


def fake_github(monkeypatch, *, proof=True, lock=True, status='completed', conclusion='success',
                head=SHA, event='workflow_dispatch', payload=None):
    """Answer the three read-only GitHub questions the module asks."""
    def gh(args):
        endpoint = args[1]
        if 'artifacts?name=graf-full-ci-' in endpoint:
            rows = [dict(name=f'graf-full-ci-{KEY}', expired=False, id=7, workflow_run=dict(id=RUN))] if proof else []
            return json.dumps(dict(artifacts=rows)).encode()
        if 'artifacts?name=graf-full-lock-' in endpoint:
            rows = [dict(name=f'graf-full-lock-{KEY}', expired=False, id=6, workflow_run=dict(id=RUN))] if lock else []
            return json.dumps(dict(artifacts=rows)).encode()
        if endpoint.endswith(f'/actions/runs/{RUN}'):
            return json.dumps(dict(name='release-full', path='.github/workflows/release-full.yml', event=event,
                                   head_sha=head, status=status, conclusion=conclusion, run_attempt=1,
                                   html_url='https://example.invalid/run')).encode()
        raise AssertionError(endpoint)

    def download(command, **_kwargs):
        target = Path(command[command.index('--dir') + 1])
        (target / f'authoritative-{KEY}.json').write_bytes(payload if payload is not None else json.dumps(evidence()).encode())

    monkeypatch.setattr(PROOF, 'gh', gh)
    monkeypatch.setattr(PROOF.subprocess, 'run', download)


@pytest.mark.parametrize('kwargs, expected', [
    (dict(proof=False, lock=False), 'absent'),
    (dict(proof=False, status='in_progress', conclusion=None), 'running'),
    (dict(proof=False, conclusion='failure'), 'failed'),
    (dict(conclusion='cancelled'), 'failed'),
    (dict(), 'passed'),
])
def test_state_of_the_full_check_of_one_commit(monkeypatch, kwargs, expected):
    fake_github(monkeypatch, **kwargs)
    assert PROOF.state('owner/repo', SHA)['state'] == expected


@pytest.mark.parametrize('kwargs', [dict(head=OTHER), dict(event='push')])
def test_a_run_for_another_commit_or_event_is_never_this_commit_proof(monkeypatch, kwargs):
    fake_github(monkeypatch, **kwargs)
    with pytest.raises(PROOF.ProofError, match='not an exact-SHA release-full run'):
        PROOF.state('owner/repo', SHA)


@pytest.mark.parametrize('payload, message', [
    (json.dumps(evidence(OTHER)).encode(), 'another key'),
    (json.dumps(evidence(candidate_id='rc-20261211T000000Z-aaaaaaaaaaaa')).encode(), 'another key'),
    (json.dumps(evidence(authoritative_full=False)).encode(), 'invalid'),
    (json.dumps(evidence(run_id='github-full-1')).encode(), 'another run'),
])
def test_fetch_refuses_evidence_that_is_not_this_commit_full_check(monkeypatch, payload, message):
    fake_github(monkeypatch, payload=payload)
    with pytest.raises(PROOF.ProofError, match=message):
        PROOF.fetch('owner/repo', SHA)


def test_fetch_refuses_a_check_that_has_not_passed(monkeypatch):
    fake_github(monkeypatch, proof=False, conclusion='failure')
    with pytest.raises(PROOF.ProofError, match='is failed, not passed'):
        PROOF.fetch('owner/repo', SHA)


def test_verify_needs_the_exact_bytes_github_holds(monkeypatch, tmp_path):
    fake_github(monkeypatch)
    local = tmp_path / 'evidence.json'
    local.write_bytes(json.dumps(evidence()).encode())
    assert PROOF.verify('owner/repo', SHA, local)['state'] == 'passed'
    local.write_bytes(json.dumps(evidence(), indent=1).encode())
    with pytest.raises(PROOF.ProofError, match='differs from the GitHub'):
        PROOF.verify('owner/repo', SHA, local)


# --- the deploy gate -------------------------------------------------------

def safe_env(**extra):
    """An environment in which the real deploy script can never reach a real host."""
    env = dict(os.environ, TWOBRAIN_DEPLOY_HOST='invalid.invalid', TWOBRAIN_DEPLOY_PATH='/nonexistent', **extra)
    for name in ('GRAF_RELEASE_CANDIDATE', 'GRAF_RELEASE_SHA_PROOF', 'GRAF_RELEASE_EVIDENCE',
                 'GRAF_RELEASE_READY_SNAPSHOT', 'GRAF_SKIP_LOCAL_CI_EVIDENCE'):
        env.pop(name, None)
    return env


def gate(tmp_path, *, decision_changes=None, github_payload=None, extra=()):
    """Run the real deploy script in dry-run mode with a fake `gh` on PATH."""
    body = json.dumps(evidence()).encode()
    local = tmp_path / 'evidence.json'
    local.write_bytes(body)
    record = dict(schema_version=1, status='go', candidate_id=KEY, source_sha=SHA,
                  full_evidence_digest='sha256:' + hashlib.sha256(body).hexdigest())
    record.update(decision_changes or {})
    decision = tmp_path / 'decision.json'
    decision.write_text(json.dumps(record))
    remote = tmp_path / 'remote.json'
    remote.write_bytes(body if github_payload is None else github_payload)
    fake = tmp_path / 'bin' / 'gh'
    fake.parent.mkdir()
    fake.write_text(textwrap.dedent(f'''\
        #!/usr/bin/env bash
        case "$*" in
          *"artifacts?name=graf-full-ci-"*) echo '{{"artifacts":[{{"name":"graf-full-ci-{KEY}","expired":false,"id":7,"workflow_run":{{"id":{RUN}}}}}]}}' ;;
          *"artifacts?name=graf-full-lock-"*) echo '{{"artifacts":[]}}' ;;
          *"actions/runs/{RUN}"*) echo '{{"name":"release-full","path":".github/workflows/release-full.yml","event":"workflow_dispatch","head_sha":"{SHA}","status":"completed","conclusion":"success","run_attempt":1,"html_url":"u"}}' ;;
          "run download"*) while [[ "$1" != "--dir" ]]; do shift; done; cp "{remote}" "$2/authoritative-{KEY}.json" ;;
          *) exit 9 ;;
        esac
    '''))
    fake.chmod(0o755)
    env = safe_env(PATH=f'{fake.parent}:{os.environ["PATH"]}')
    return subprocess.run(['bash', 'infra/scripts/cd-remote.sh', '--dry-run', '--branch', 'master',
                           '--sha-proof', str(decision), '--evidence', str(local), *extra],
                          cwd=ROOT, env=env, text=True, capture_output=True)


def test_deploy_gate_accepts_the_proof_of_the_exact_commit(tmp_path):
    result = gate(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'release_sha_proof=go' in result.stdout
    assert 'deploy_result=dry_run' in result.stdout
    assert 'local_ci=authoritative_full_reused' in result.stdout
    # The per-PR proofs of the older path are not re-checked here, and the report says so.
    assert 'candidate_gates=sha_proof_full_check_only' in result.stdout


@pytest.mark.parametrize('changes, reason', [
    (dict(status='no-go'), 'sha_proof_invalid'),
    (dict(source_sha=OTHER), 'sha_proof_invalid'),
    (dict(candidate_id=f'rc-sha-{OTHER}'), 'sha_proof_invalid'),
    (dict(full_evidence_digest='sha256:' + 'd' * 64), 'sha_proof_invalid'),
])
def test_deploy_gate_refuses_a_decision_for_anything_else(tmp_path, changes, reason):
    result = gate(tmp_path, decision_changes=changes)
    assert result.returncode == 1
    assert f'reason={reason}' in result.stdout
    assert 'deploy_result=dry_run' not in result.stdout


def test_deploy_gate_refuses_evidence_github_does_not_hold(tmp_path):
    result = gate(tmp_path, github_payload=json.dumps(evidence(), indent=1).encode())
    assert result.returncode == 1
    assert 'reason=sha_proof_not_confirmed_by_github' in result.stdout


def test_deploy_gate_refuses_two_kinds_of_approval_at_once(tmp_path):
    result = gate(tmp_path, extra=('--candidate', str(tmp_path / 'decision.json')))
    assert result.returncode == 1
    assert 'reason=conflicting_release_approvals' in result.stdout


def test_execute_still_needs_an_approval():
    result = subprocess.run(['bash', 'infra/scripts/cd-remote.sh', '--execute', '--branch', 'master'],
                            cwd=ROOT, env=safe_env(), text=True, capture_output=True)
    assert result.returncode == 1
    assert 'reason=release_candidate_required' in result.stdout


# --- the release command ---------------------------------------------------

def test_next_version_is_free_and_never_goes_backwards(monkeypatch):
    monkeypatch.setattr(SHIP, 'published_tags', lambda _repo: [
        dict(tagName='v2026.12.11.1', isDraft=False), dict(tagName='v2026.12.11.3', isDraft=True),
        dict(tagName='v2026.12.10.9', isDraft=False)])
    monkeypatch.setattr(SHIP, 'out', lambda *_args, **_kwargs: 'abc\trefs/tags/v2026.12.11.2\nabc\trefs/tags/v2026.12.11.2^{}')
    assert SHIP.next_version('owner/repo', dt.date(2026, 12, 11)) == 'v2026.12.11.4'
    assert SHIP.next_version('owner/repo', dt.date(2026, 12, 12)) == 'v2026.12.12.1'
    # A clock behind the newest release must not produce an older version.
    assert SHIP.next_version('owner/repo', dt.date(2026, 12, 10)) == 'v2026.12.11.4'


def test_previous_release_ignores_drafts_prereleases_and_foreign_tags(monkeypatch):
    monkeypatch.setattr(SHIP, 'published_tags', lambda _repo: [
        dict(tagName='v2026.12.11.3', isDraft=True, isPrerelease=False, publishedAt='0001-01-01T00:00:00Z'),
        dict(tagName='v2026.12.11.2', isDraft=False, isPrerelease=True, publishedAt='2026-12-11T12:00:00Z'),
        dict(tagName='windows-0.1.0.7', isDraft=False, isPrerelease=False, publishedAt='2026-12-11T13:00:00Z'),
        dict(tagName='v2026.12.11.1', isDraft=False, isPrerelease=False, publishedAt='2026-12-11T10:00:00Z'),
        dict(tagName='v2026.12.10.8', isDraft=False, isPrerelease=False, publishedAt='2026-12-10T10:00:00Z')])
    assert SHIP.previous_tag('owner/repo') == 'v2026.12.11.1'


def test_notes_cover_what_a_release_must_say():
    items = [dict(feature_id=304, category='Changed', release_notes='Полная проверка идёт сама.', issue=8272,
                  compatibility='Прежний путь не меняется.', known_limitations=['Одиннадцать заданий на слияние.'])]
    notes = SHIP.render_notes('v2026.12.11.1', SHA, 'v2026.12.10.8', items, 'https://example.invalid/run', 'owner/repo')
    for heading in ('## Что изменилось', '## Проверка', '## Совместимость', '## Известные ограничения', '## Ссылки'):
        assert heading in notes
    assert '**F304** (Changed): Полная проверка идёт сама.' in notes
    assert SHA in notes and 'https://example.invalid/run' in notes
    assert 'compare/v2026.12.10.8...v2026.12.11.1' in notes and 'issues/8272' in notes
    assert 'Служебный выпуск' in SHIP.render_notes('v1', SHA, 'v0', [], 'u', 'owner/repo')
    commit_notes = SHIP.render_notes(
        'v2026.12.30.5', SHA, 'v2026.12.30.4', [], 'https://example.invalid/run', 'owner/repo', False,
        ['[scoped] Пример изменения (#1)'],
    )
    assert '- [scoped] Пример изменения (#1)' in commit_notes
    assert 'Служебный выпуск' not in commit_notes


def test_decision_binds_commit_key_and_evidence_bytes_and_is_written_once(monkeypatch, tmp_path):
    monkeypatch.setattr(SHIP, 'ROOT', tmp_path)
    local = tmp_path / 'evidence.json'
    local.write_bytes(b'{"x": 1}')
    path = SHIP.write_decision(SHA, 'v2026.12.11.1', local)
    first = path.read_bytes()
    record = json.loads(first)
    assert record['status'] == 'go' and record['candidate_id'] == KEY and record['source_sha'] == SHA
    assert record['full_evidence_digest'] == 'sha256:' + hashlib.sha256(b'{"x": 1}').hexdigest()
    # The server keeps this digest for the attempt: a later run must present the same bytes.
    assert SHIP.write_decision(SHA, 'v2026.12.11.2', local).read_bytes() == first
    local.write_bytes(b'{"x": 2}')
    with pytest.raises(SHIP.ShipError, match='другому доказательству'):
        SHIP.write_decision(SHA, 'v2026.12.11.1', local)


def test_a_failed_full_check_stops_the_release_and_starts_nothing(monkeypatch):
    monkeypatch.setattr(SHIP.proof, 'state', lambda _repo, _sha: dict(state='failed', url='https://example.invalid/run', run_id=RUN))
    started = []
    monkeypatch.setattr(SHIP.subprocess, 'run', lambda *args, **kwargs: started.append(args))
    with pytest.raises(SHIP.ShipError, match='упал'):
        SHIP.ensure_proof('owner/repo', SHA, wait=True)
    assert started == []


def fake_helper(monkeypatch, *, code, attempt=1, state_after=None, conclusion='failure'):
    """A failed full check and a stand-in for release_ci_retry.py; records how it was called."""
    calls = []
    states = [dict(state='failed', conclusion=conclusion, attempt=attempt, run_id=RUN, sha=SHA, url='u')]
    if state_after:
        states.append(state_after)

    def run(command, **kwargs):
        calls.append((command, kwargs))
        text = 'release_ci_job=11 role=infrastructure reason=runner_not_acquired\nnoise\n'
        text += 'release_ci_rerun=started reason=runner_not_acquired\n' if code == 0 else 'release_ci_rerun=declined reason=test_failure\n'
        return subprocess.CompletedProcess(command, code, text, '')

    monkeypatch.setattr(PROOF, 'state', lambda _repo, _sha: states.pop(0) if len(states) > 1 else states[0])
    monkeypatch.setattr(PROOF.subprocess, 'run', run)
    return calls


def test_a_job_github_lost_is_started_again_by_the_shared_retry_helper(monkeypatch):
    calls = fake_helper(monkeypatch, code=0, attempt=2)
    result = PROOF.retry_infrastructure('owner/repo', SHA)
    assert result['retried'] and result['state'] == 'running'
    assert result['report'].splitlines() == ['release_ci_job=11 role=infrastructure reason=runner_not_acquired',
                                             'release_ci_rerun=started reason=runner_not_acquired']
    ((command, kwargs),) = calls
    # run id, the commit key, the commit and the number of retries already used
    assert command[1:] == [str(ROOT / 'scripts' / 'release_ci_retry.py'), str(RUN), KEY, SHA, '1']
    assert kwargs['env']['GH_REPO'] == 'owner/repo'


def test_a_retry_the_helper_declines_leaves_the_check_failed(monkeypatch):
    fake_helper(monkeypatch, code=1)
    result = PROOF.retry_infrastructure('owner/repo', SHA)
    assert result['retried'] is False and result['state'] == 'failed'
    assert 'release_ci_rerun=declined reason=test_failure' in result['report']


def test_the_retry_limit_is_never_exceeded(monkeypatch):
    calls = fake_helper(monkeypatch, code=0, attempt=PROOF.MAX_RUN_ATTEMPTS)
    assert PROOF.retry_infrastructure('owner/repo', SHA)['retried'] is False
    assert calls == []


def test_a_retry_someone_else_started_counts_as_running(monkeypatch):
    fake_helper(monkeypatch, code=1, state_after=dict(state='running', run_id=RUN, sha=SHA, url='u', attempt=2))
    assert PROOF.retry_infrastructure('owner/repo', SHA)['retried'] is True


def test_the_shared_retry_helper_accepts_the_commit_key_and_knows_the_jobs():
    helper = load('release_ci_retry')
    assert helper.MAX_RERUNS == PROOF.MAX_RUN_ATTEMPTS - 1
    full = (ROOT / '.github/workflows/release-full.yml').read_text()
    for name in helper.SINGLE_JOBS:
        assert f'name: {name}' in full
    assert helper.main([str(RUN), KEY, SHA, '9'], gh=lambda *_a, **_k: b'{}') == 1      # well-formed input, limit refused


def test_the_release_waits_for_a_retried_full_check_instead_of_stopping(monkeypatch, tmp_path):
    answers = iter([dict(state='failed', url='u', run_id=RUN), dict(state='failed', url='u', run_id=RUN)])
    retries = iter([dict(retried=True, report='release_ci_rerun=started reason=runner_not_acquired'), dict(retried=False)])
    monkeypatch.setattr(SHIP.proof, 'state', lambda _repo, _sha: next(answers))
    monkeypatch.setattr(SHIP.proof, 'retry_infrastructure', lambda _repo, _sha: next(retries))
    monkeypatch.setattr(SHIP.time, 'sleep', lambda _seconds: None)
    with pytest.raises(SHIP.ShipError, match='упал'):
        SHIP.ensure_proof('owner/repo', SHA, wait=True)
    assert next(retries, None) is None      # the first failure was retried, the second one stopped the release


def follow(monkeypatch, states, retries=()):
    """Run PROOF.watch over a scripted sequence of states and retry decisions."""
    states, retries, clock = iter(states), iter(retries), iter(range(0, 100000, 60))
    monkeypatch.setattr(PROOF, 'state', lambda _repo, _sha: next(states))
    monkeypatch.setattr(PROOF, 'retry_infrastructure', lambda _repo, _sha: next(retries))
    final = PROOF.watch('owner/repo', SHA, sleep=lambda _seconds: None, clock=lambda: next(clock))
    assert next(retries, None) is None
    return final


def test_the_watch_ends_green_only_with_a_passed_full_check(monkeypatch):
    running, passed, failed = dict(state='running'), dict(state='passed'), dict(state='failed')
    assert follow(monkeypatch, [dict(state='absent'), running, running, passed])['state'] == 'passed'
    # a job GitHub lost is started again and the watch goes on to the real result
    assert follow(monkeypatch, [running, failed, running, passed], [dict(retried=True, report='r')])['state'] == 'passed'
    # a real failure, or a second failure after the retry, ends it red
    assert follow(monkeypatch, [running, failed], [dict(retried=False)])['state'] == 'failed'
    assert follow(monkeypatch, [failed, running, failed], [dict(retried=True), dict(retried=False)])['state'] == 'failed'
    # a full check that never appears is not waited for forever
    assert follow(monkeypatch, [dict(state='absent')] * 20)['state'] == 'absent'


def test_a_running_full_check_is_reported_when_not_waiting(monkeypatch):
    monkeypatch.setattr(SHIP.proof, 'state', lambda _repo, _sha: dict(state='running', url='https://example.invalid/run', run_id=RUN))
    with pytest.raises(SHIP.ShipError, match='ещё не закончен'):
        SHIP.ensure_proof('owner/repo', SHA, wait=False)


def test_a_fresh_commit_waits_for_master_full_instead_of_starting_a_second_check(monkeypatch):
    now = 1_800_000_000.0

    def stamp(seconds):
        return dt.datetime.fromtimestamp(now - seconds, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    answers = {}
    monkeypatch.setattr(SHIP.proof, 'gh', lambda _args: json.dumps(dict(workflow_runs=answers['runs'])).encode())
    monkeypatch.setattr(SHIP, 'out', lambda *_args, **_kwargs: str(int(now - answers.get('commit_age', 0))))
    answers.update(runs=[], commit_age=30)
    assert not SHIP.dispatch_allowed('owner/repo', SHA, now)          # the push event is still on its way
    answers.update(runs=[], commit_age=900)
    assert SHIP.dispatch_allowed('owner/repo', SHA, now)              # master-full never ran for it
    answers.update(runs=[dict(status='in_progress', updated_at=stamp(5))])
    assert not SHIP.dispatch_allowed('owner/repo', SHA, now)
    answers.update(runs=[dict(status='completed', updated_at=stamp(20))])
    assert not SHIP.dispatch_allowed('owner/repo', SHA, now)          # its run is about to appear
    answers.update(runs=[dict(status='completed', updated_at=stamp(900))])
    assert SHIP.dispatch_allowed('owner/repo', SHA, now)              # it skipped this commit


def test_a_version_that_could_not_be_published_is_refused_before_production(monkeypatch):
    def view(code, text, error=''):
        monkeypatch.setattr(
            SHIP.subprocess, 'run', lambda *_a, **_k: subprocess.CompletedProcess([], code, text, error)
        )

    def missing():
        view(1, '', 'release not found\n')

    stable = '{"isDraft":false,"isPrerelease":false}'
    version = 'v2026.12.11.1'
    monkeypatch.setattr(SHIP, 'local_tag_commit', lambda _version: None)
    monkeypatch.setattr(SHIP, 'remote_tag_commit', lambda _version: OTHER)
    missing()
    with pytest.raises(SHIP.ShipError, match='другой коммит'):
        SHIP.require_version_free('owner/repo', version, SHA)
    # a tag left in this checkout would stop publishing after the deploy
    monkeypatch.setattr(SHIP, 'remote_tag_commit', lambda _version: None)
    monkeypatch.setattr(SHIP, 'local_tag_commit', lambda _version: OTHER)
    with pytest.raises(SHIP.ShipError, match='локальный тег'):
        SHIP.require_version_free('owner/repo', version, SHA)
    monkeypatch.setattr(SHIP, 'local_tag_commit', lambda _version: SHA)
    SHIP.require_version_free('owner/repo', version, SHA)
    # a release without a tag on this commit
    view(0, stable)
    with pytest.raises(SHIP.ShipError, match='уже существует'):
        SHIP.require_version_free('owner/repo', version, SHA)
    # a draft is never taken for a published release, even with the tag on this commit
    monkeypatch.setattr(SHIP, 'remote_tag_commit', lambda _version: SHA)
    view(0, '{"isDraft":true,"isPrerelease":false}')
    with pytest.raises(SHIP.ShipError, match='черновик'):
        SHIP.require_version_free('owner/repo', version, SHA)
    # a prerelease is not the stable release either
    view(0, '{"isDraft":false,"isPrerelease":true}')
    with pytest.raises(SHIP.ShipError, match='предварительный'):
        SHIP.require_version_free('owner/repo', version, SHA)
    for unreadable in ('not json', '{"isDraft":false}'):
        view(0, unreadable)
        with pytest.raises(SHIP.ShipError, match='не удалось прочитать'):
            SHIP.require_version_free('owner/repo', version, SHA)
    # only GitHub's own "not found" frees a number: a failed lookup says nothing
    monkeypatch.setattr(SHIP, 'remote_tag_commit', lambda _version: None)
    for error in ('', 'HTTP 502: Bad Gateway\n', 'error connecting to api.github.com\n', 'HTTP 401: Bad credentials\n'):
        view(1, '', error)
        with pytest.raises(SHIP.ShipError, match='не удалось проверить выпуск'):
            SHIP.require_version_free('owner/repo', version, SHA)
    monkeypatch.setattr(SHIP, 'remote_tag_commit', lambda _version: SHA)
    # a repeat for the same commit and an untouched number both pass
    view(0, stable)
    SHIP.require_version_free('owner/repo', version, SHA)
    monkeypatch.setattr(SHIP, 'remote_tag_commit', lambda _version: None)
    missing()
    SHIP.require_version_free('owner/repo', version, SHA)


def test_the_default_version_date_is_utc_on_any_host(monkeypatch):
    monkeypatch.setattr(SHIP, 'published_tags', lambda _repo: [])
    monkeypatch.setattr(SHIP, 'out', lambda *_args, **_kwargs: '')

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            assert tz is dt.timezone.utc          # the host's own time zone must not matter
            return dt.datetime(2026, 12, 11, 23, 59, tzinfo=dt.timezone.utc)

    monkeypatch.setattr(SHIP.dt, 'datetime', Clock)
    assert SHIP.next_version('owner/repo') == 'v2026.12.11.1'


def git_repo(tmp_path):
    """A real repository with a bare origin, so tag and push behaviour is the real one."""
    origin = tmp_path / 'origin.git'
    work = tmp_path / 'work'

    def run(*args, cwd=work):
        return subprocess.run(['git', *args], cwd=cwd, check=True, text=True, capture_output=True).stdout.strip()

    subprocess.run(['git', 'init', '--quiet', '--bare', str(origin)], check=True)
    subprocess.run(['git', 'init', '--quiet', '-b', 'master', str(work)], check=True)
    run('config', 'user.email', 'ship@example.invalid')
    run('config', 'user.name', 'ship')
    run('remote', 'add', 'origin', str(origin))
    (work / 'changes' / 'unreleased').mkdir(parents=True)
    (work / 'file').write_text('one')
    run('add', '-A')
    run('commit', '--quiet', '-m', 'one')
    run('tag', '-a', 'v2026.12.10.8', '-m', 'previous')
    (work / 'changes' / 'unreleased' / 'F304.yaml').write_text(
        'schema_version: 1\nfeature_id: 304\ncategory: Changed\nsummary: "Тест"\nissue: 8272\n'
        'tasks: [T005]\ncompatibility: "Нет."\nknown_limitations:\n  - "Нет."\nrelease_notes: "Тестовая запись."\n')
    (work / 'changes' / 'unreleased' / 'README.md').write_text('not a fragment')
    run('add', '-A')
    run('commit', '--quiet', '-m', 'two')
    run('push', '--quiet', 'origin', 'master', 'v2026.12.10.8')
    return work, run


def test_fragments_are_the_ones_changed_since_the_previous_release(monkeypatch, tmp_path):
    work, run = git_repo(tmp_path)
    monkeypatch.setattr(SHIP, 'ROOT', work)
    items = SHIP.fragments('v2026.12.10.8', run('rev-parse', 'HEAD'))
    assert [item['feature_id'] for item in items] == [304]
    assert items[0]['release_notes'] == 'Тестовая запись.'
    assert SHIP.fragments('v2026.12.10.8', run('rev-parse', 'v2026.12.10.8^{commit}')) == []


def test_publish_can_be_repeated_after_any_partial_failure(monkeypatch, tmp_path):
    work, run = git_repo(tmp_path)
    monkeypatch.setattr(SHIP, 'ROOT', work)
    sha = run('rev-parse', 'HEAD')
    notes = tmp_path / 'notes.md'
    notes.write_text('notes')
    releases = []
    draft = dict(json='{"isDraft":false,"isPrerelease":false}')
    real_run = subprocess.run

    def fake_run(command, **kwargs):
        if command[0] == 'gh':
            if command[1:3] == ['release', 'view']:
                if not releases:
                    return subprocess.CompletedProcess(command, 1, '', 'release not found\n')
                return subprocess.CompletedProcess(command, 0, draft['json'], '')
            releases.append(command)
            return subprocess.CompletedProcess(command, 0, '', '')
        return real_run(command, **kwargs)

    monkeypatch.setattr(SHIP.subprocess, 'run', fake_run)
    # First attempt got as far as the local tag and then lost the network.
    run('tag', '-a', 'v2026.12.11.1', sha, '-m', 'GRAF v2026.12.11.1')
    assert SHIP.remote_tag_commit('v2026.12.11.1') is None
    SHIP.publish('owner/repo', 'v2026.12.11.1', sha, notes)
    assert SHIP.remote_tag_commit('v2026.12.11.1') == sha
    assert len(releases) == 1
    SHIP.publish('owner/repo', 'v2026.12.11.1', sha, notes)          # a full repeat changes nothing
    assert len(releases) == 1
    with pytest.raises(SHIP.ShipError, match='другой коммит'):
        SHIP.publish('owner/repo', 'v2026.12.11.1', run('rev-parse', 'HEAD~1'), notes)
    draft['json'] = '{"isDraft":true,"isPrerelease":false}'          # a draft is not a published release
    with pytest.raises(SHIP.ShipError, match='черновиком'):
        SHIP.publish('owner/repo', 'v2026.12.11.1', sha, notes)
    draft['json'] = '{"isDraft":false,"isPrerelease":true}'          # neither is a prerelease
    with pytest.raises(SHIP.ShipError, match='предварительный'):
        SHIP.publish('owner/repo', 'v2026.12.11.1', sha, notes)
    assert len(releases) == 1


def run_main(monkeypatch, tmp_path, argv, *, deploy_fails=False, publish_fails=False, github=(None, 'absent')):
    """Drive the real main() with every outside effect replaced and recorded.

    `github` is what GitHub holds for the version: the commit of its tag and the state of its release.
    """
    calls = []
    monkeypatch.setattr(SHIP, 'ROOT', tmp_path)
    monkeypatch.setattr(SHIP, 'STEPS', [])
    monkeypatch.setattr(SHIP.sys, 'argv', ['ship.py', *argv])
    monkeypatch.setattr(SHIP.subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a, 0, '', ''))
    monkeypatch.setattr(SHIP.proof, 'repository_from_origin', lambda: 'owner/repo')
    monkeypatch.setattr(SHIP.proof, 'state', lambda _repo, _sha: dict(state='passed', url='u'))
    monkeypatch.setattr(SHIP, 'preflight', lambda: SHA)
    monkeypatch.setattr(SHIP, 'out', lambda *_a, **_k: SHA)
    evidence_file = tmp_path / 'evidence.json'
    evidence_file.write_text('{}')
    monkeypatch.setattr(SHIP, 'ensure_proof', lambda *_a, **_k: (evidence_file, dict(url='u', run_id=RUN)))
    monkeypatch.setattr(SHIP, 'next_version', lambda _repo: 'v2026.12.11.1')
    monkeypatch.setattr(SHIP, 'require_version_free', lambda *_a: None)
    monkeypatch.setattr(SHIP, 'release_material', lambda *_a: (tmp_path / 'notes.md', 1, 'v2026.12.10.8'))
    if github is not None:
        monkeypatch.setattr(SHIP, 'remote_tag_commit', lambda _version: github[0])
        monkeypatch.setattr(SHIP, 'release_state', lambda _repo, _version: github[1])

    def deploy(mode, *_a):
        calls.append(f'deploy:{mode}')
        if mode == 'execute' and deploy_fails:
            raise SHIP.ShipError('выкладка не дала deploy_result=pass')
        return ''

    def publish(*_a):
        calls.append('publish')
        if publish_fails:
            raise SHIP.ShipError('сеть')

    monkeypatch.setattr(SHIP, 'deploy', deploy)
    monkeypatch.setattr(SHIP, 'publish', publish)
    return SHIP.main(), calls


def test_without_deploy_flag_production_is_never_touched(monkeypatch, tmp_path):
    code, calls = run_main(monkeypatch, tmp_path, [])
    assert code == 0 and calls == ['deploy:dry-run']
    assert SHIP.unpublished() == []


def test_nothing_is_published_when_the_deploy_does_not_pass(monkeypatch, tmp_path):
    code, calls = run_main(monkeypatch, tmp_path, ['--deploy'], deploy_fails=True)
    assert code == 1 and calls == ['deploy:dry-run', 'deploy:execute']
    assert SHIP.unpublished() == []


def test_a_failed_publish_is_finished_by_the_next_run_without_a_second_deploy(monkeypatch, tmp_path, capsys):
    code, calls = run_main(monkeypatch, tmp_path, ['--deploy'], publish_fails=True)
    assert code == 1 and calls == ['deploy:dry-run', 'deploy:execute', 'publish']
    assert 'production УЖЕ выложен' in capsys.readouterr().err
    assert [value['version'] for value in SHIP.unpublished()] == ['v2026.12.11.1']
    # Without --deploy the operator is told what is pending and nothing runs.
    code, calls = run_main(monkeypatch, tmp_path, [])
    assert code == 1 and calls == []
    # A tag that reached GitHub without its release is still not a published release.
    code, calls = run_main(monkeypatch, tmp_path, [], github=(SHA, 'absent'))
    assert code == 1 and calls == []
    # With --deploy only the publication is finished, even though the same commit is still the tip.
    code, calls = run_main(monkeypatch, tmp_path, ['--deploy'])
    assert code == 0 and calls == ['publish']
    assert SHIP.unpublished() == []


@pytest.mark.parametrize('record', [
    dict(version='v2026.12.11.1', source_sha=SHA, deploy_result='pass'),                   # written by the first ship.py
    dict(version='v2026.12.11.1', source_sha=SHA, deploy_result='pass', published=False),  # stopped right after publishing
])
def test_a_record_of_a_release_github_already_has_never_blocks_the_next_release(monkeypatch, tmp_path, capsys, record):
    path = tmp_path / '.dev' / 'release' / f'ship-{SHA}.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(record))
    # The release is published on this commit: the record is completed and a normal run follows.
    code, calls = run_main(monkeypatch, tmp_path, [], github=(SHA, 'published'))
    assert code == 0 and calls == ['deploy:dry-run']
    assert json.loads(path.read_text())['published'] is True
    assert 'release_record=completed version=v2026.12.11.1' in capsys.readouterr().out
    # The same record with the tag on another commit, or anything but a published release, stays pending.
    for github in ((OTHER, 'published'), (SHA, 'draft'), (SHA, 'prerelease'), (None, 'absent')):
        path.write_text(json.dumps(record))
        code, calls = run_main(monkeypatch, tmp_path, [], github=github)
        assert code == 1 and calls == []
        assert [value['version'] for value in SHIP.unpublished()] == ['v2026.12.11.1']


def test_a_release_lookup_that_failed_stops_the_run_before_production(monkeypatch, tmp_path, capsys):
    path = tmp_path / '.dev' / 'release' / f'ship-{SHA}.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(dict(version='v2026.12.11.1', source_sha=SHA, deploy_result='pass')))
    code, calls = run_main(monkeypatch, tmp_path, ['--deploy'], github=None)
    assert code == 1 and calls == []
    assert 'не удалось' in capsys.readouterr().err


def test_ship_notes_reflect_macos_inclusion():
    notes = SHIP.render_notes('v2026.12.19.1', SHA, 'v2026.12.18.1', [], 'https://example.invalid/run', 'owner/repo', True)
    assert 'graf.pkg' in notes and 'graf-appcast.xml' in notes
    assert 'не входит' not in notes


def test_ship_deploy_forwards_with_minio_backup_flag(monkeypatch, tmp_path):
    monkeypatch.setattr(SHIP, 'ROOT', tmp_path)
    (tmp_path / '.dev' / 'release').mkdir(parents=True)
    decision = tmp_path / 'decision.json'
    evidence_file = tmp_path / 'evidence.json'
    recorded = []

    class FakeProc:
        def __init__(self, command, **_kwargs):
            recorded.append(command)
            self.stdout = iter(['deploy_result=dry_run\n'])

        def wait(self):
            return 0

    monkeypatch.setattr(SHIP.subprocess, 'Popen', FakeProc)
    SHIP.deploy('dry-run', decision, evidence_file, 'dry_run', False)
    SHIP.deploy('dry-run', decision, evidence_file, 'dry_run', True)
    assert '--with-minio-backup' not in recorded[0]
    assert '--with-minio-backup' in recorded[1]


def test_ship_with_macos_runs_full_unified_publish_sequence(monkeypatch, tmp_path):
    work, run = git_repo(tmp_path)
    monkeypatch.setattr(SHIP, 'ROOT', work)
    monkeypatch.setattr(SHIP, 'STEPS', [])
    sha = run('rev-parse', 'HEAD')
    version = 'v2026.12.19.1'
    bare = '2026.12.19.1'
    notes = work / 'notes.md'
    notes.write_text('notes\n', encoding='utf-8')

    notary_final = work / 'apps' / 'macos' / '.build' / 'notary' / f'{bare}-{sha}-app' / 'final'
    updates_dir = work / 'apps' / 'macos' / '.build' / 'updates'
    state = {'release': 'absent', 'assets': []}
    commands = []
    real_run = subprocess.run

    def fake_run(command, **kwargs):
        commands.append(list(command))
        if command[:2] == ['sh', SHIP.APP_UPDATE_SCRIPT]:
            if '--phase' in command and command[command.index('--phase') + 1] == 'prepare':
                notary_final.mkdir(parents=True, exist_ok=True)
                (notary_final / f'GRAF-{bare}-candidate.zip').write_bytes(b'cand-zip')
                (notary_final / f'GRAF-{bare}.pkg').write_bytes(b'signed-pkg')
                handoff = work / 'apps' / 'macos' / '.build' / 'release-state' / f'{bare}.handoff'
                handoff.parent.mkdir(parents=True, exist_ok=True)
                handoff.write_text(f'version={bare}\nsource={sha}\n', encoding='utf-8')
            elif '--phase' in command and command[command.index('--phase') + 1] == 'publish':
                assert state['release'] == 'draft'
                assert f'GRAF-{bare}-candidate.zip' in state['assets']
                assert f'release-notes-v{bare}.md' in state['assets']
                updates_dir.mkdir(parents=True, exist_ok=True)
                (updates_dir / f'GRAF-{bare}.zip').write_bytes(b'sparkle-zip')
                (updates_dir / 'graf-appcast.xml').write_text(
                    f'<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">'
                    f'<channel><item><sparkle:version>{bare}</sparkle:version></item></channel></rss>',
                    encoding='utf-8',
                )
            return subprocess.CompletedProcess(command, 0, '', '')
        if command[:2] == ['bash', SHIP.PUBLISH_APPCAST_SCRIPT]:
            assert state['release'] == 'published'
            assert f'GRAF-{bare}.pkg' in state['assets']
            return subprocess.CompletedProcess(command, 0, '', '')
        if command[0] == 'gh':
            if command[1:3] == ['release', 'view']:
                if state['release'] == 'absent':
                    return subprocess.CompletedProcess(command, 1, '', 'release not found\n')
                if 'assets' in command:
                    return subprocess.CompletedProcess(command, 0, json.dumps({'assets': []}), '')
                is_draft = state['release'] == 'draft'
                return subprocess.CompletedProcess(
                    command, 0, json.dumps({'isDraft': is_draft, 'isPrerelease': False}), ''
                )
            if command[1:3] == ['release', 'create']:
                assert '--draft' in command
                state['release'] = 'draft'
                return subprocess.CompletedProcess(command, 0, '', '')
            if command[1:3] == ['release', 'upload']:
                state['assets'].append(Path(command[-1]).name)
                return subprocess.CompletedProcess(command, 0, '', '')
            if command[1:3] == ['release', 'edit'] and '--draft=false' in command:
                state['release'] = 'published'
                return subprocess.CompletedProcess(command, 0, '', '')
        return real_run(command, **kwargs)

    monkeypatch.setattr(SHIP.subprocess, 'run', fake_run)
    SHIP.publish_macos('owner/repo', version, sha, notes)

    assert SHIP.remote_tag_commit(version) == sha
    assert state['release'] == 'published'
    assert state['assets'] == [
        f'GRAF-{bare}-candidate.zip',
        f'release-notes-v{bare}.md',
        f'GRAF-{bare}.pkg',
    ]
    prepare_idx = next(i for i, c in enumerate(commands) if c[:2] == ['sh', SHIP.APP_UPDATE_SCRIPT] and 'prepare' in c)
    push_idx = next(i for i, c in enumerate(commands) if c[:3] == ['git', 'push', 'origin'])
    draft_idx = next(i for i, c in enumerate(commands) if c[:3] == ['gh', 'release', 'create'] and '--draft' in c)
    sign_idx = next(i for i, c in enumerate(commands) if c[:2] == ['sh', SHIP.APP_UPDATE_SCRIPT] and 'publish' in c)
    edit_idx = next(i for i, c in enumerate(commands) if c[:3] == ['gh', 'release', 'edit'] and '--draft=false' in c)
    appcast_idx = next(i for i, c in enumerate(commands) if c[:2] == ['bash', SHIP.PUBLISH_APPCAST_SCRIPT])
    verify_idx = next(i for i, c in enumerate(commands) if '--verify-feed-only' in c)
    assert prepare_idx < push_idx < draft_idx < sign_idx < edit_idx < appcast_idx < verify_idx
    appcast_cmd = commands[appcast_idx]
    assert '--pkg' in appcast_cmd
    assert appcast_cmd[appcast_cmd.index('--pkg') + 1] == str(notary_final / f'GRAF-{bare}.pkg')
    assert appcast_cmd[appcast_cmd.index('--source-sha') + 1] == sha


def test_ship_macos_prepare_reuses_matching_notary_artifacts(monkeypatch, tmp_path):
    monkeypatch.setattr(SHIP, 'ROOT', tmp_path)
    bare = '2026.12.19.1'
    notary_final = tmp_path / 'apps' / 'macos' / '.build' / 'notary' / f'{bare}-{SHA}-app' / 'final'
    notary_final.mkdir(parents=True)
    (notary_final / f'GRAF-{bare}-candidate.zip').write_bytes(b'zip')
    (notary_final / f'GRAF-{bare}.pkg').write_bytes(b'pkg')
    handoff = tmp_path / 'apps' / 'macos' / '.build' / 'release-state' / f'{bare}.handoff'
    handoff.parent.mkdir(parents=True)
    handoff.write_text(f'version={bare}\nsource={SHA}\n', encoding='utf-8')
    invoked = []
    monkeypatch.setattr(SHIP.subprocess, 'run', lambda *a, **k: invoked.append(a))

    cand, pkg = SHIP.macos_prepare(bare, SHA)
    assert cand == notary_final / f'GRAF-{bare}-candidate.zip'
    assert pkg == notary_final / f'GRAF-{bare}.pkg'
    assert invoked == []


def test_ship_with_macos_dry_run_and_resume_behavior(monkeypatch, tmp_path):
    ran = []

    def fake_subproc(cmd, **kwargs):
        ran.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, '', '')

    code, calls = run_main(monkeypatch, tmp_path, ['--with-macos'])
    assert code == 0 and calls == ['deploy:dry-run']

    # Now test that a failed publish_macos after GitHub Release went public still stays pending and resumes!
    monkeypatch.setattr(SHIP, 'ROOT', tmp_path)
    monkeypatch.setattr(SHIP, 'STEPS', [])
    monkeypatch.setattr(SHIP.sys, 'argv', ['ship.py', '--deploy', '--with-macos'])
    monkeypatch.setattr(SHIP.subprocess, 'run', fake_subproc)
    monkeypatch.setattr(SHIP.proof, 'repository_from_origin', lambda: 'owner/repo')
    monkeypatch.setattr(SHIP.proof, 'state', lambda _repo, _sha: dict(state='passed', url='u'))
    monkeypatch.setattr(SHIP, 'preflight', lambda: SHA)
    monkeypatch.setattr(SHIP, 'out', lambda *_a, **_k: SHA)
    monkeypatch.setattr(SHIP, 'remote_tag_commit', lambda _v: SHA)
    monkeypatch.setattr(SHIP, 'release_state', lambda _r, _v: 'published')
    monkeypatch.setattr(SHIP, 'release_material', lambda *_a: (tmp_path / 'notes.md', 1, 'v2026.12.18.1'))
    SHIP.write_record(SHA, 'v2026.12.19.1', published=False, with_macos=True)

    resumed = []
    monkeypatch.setattr(SHIP, 'publish_macos', lambda repo, ver, sha, notes: resumed.append((ver, sha)))
    monkeypatch.setattr(SHIP, 'deploy', lambda *_a: (_ for _ in ()).throw(AssertionError('must not redeploy')))
    assert SHIP.main() == 0
    assert resumed == [('v2026.12.19.1', SHA)]
    assert SHIP.unpublished() == []
