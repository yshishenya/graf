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
    env = dict(os.environ, PATH=f'{fake.parent}:{os.environ["PATH"]}')
    return subprocess.run(['bash', 'infra/scripts/cd-remote.sh', '--dry-run', '--branch', 'master',
                           '--sha-proof', str(decision), '--evidence', str(local), *extra],
                          cwd=ROOT, env=env, text=True, capture_output=True)


def test_deploy_gate_accepts_the_proof_of_the_exact_commit(tmp_path):
    result = gate(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'release_sha_proof=go' in result.stdout
    assert 'deploy_result=dry_run' in result.stdout
    assert 'local_ci=authoritative_full_reused' in result.stdout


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
                            cwd=ROOT, text=True, capture_output=True)
    assert result.returncode == 1
    assert 'reason=release_candidate_required' in result.stdout


# --- the release command ---------------------------------------------------

def test_next_version_is_the_first_free_number_of_the_day(monkeypatch):
    monkeypatch.setattr(SHIP, 'published_tags', lambda _repo: [
        dict(tagName='v2026.12.11.1', isDraft=False), dict(tagName='v2026.12.11.3', isDraft=True),
        dict(tagName='v2026.12.10.9', isDraft=False)])
    monkeypatch.setattr(SHIP, 'out', lambda *_args, **_kwargs: 'abc\trefs/tags/v2026.12.11.2\nabc\trefs/tags/v2026.12.11.2^{}')
    assert SHIP.next_version('owner/repo', dt.date(2026, 12, 11)) == 'v2026.12.11.4'
    assert SHIP.next_version('owner/repo', dt.date(2026, 12, 12)) == 'v2026.12.12.1'


def test_previous_release_ignores_drafts_and_prereleases(monkeypatch):
    monkeypatch.setattr(SHIP, 'published_tags', lambda _repo: [
        dict(tagName='v2026.12.11.2', isDraft=True, isPrerelease=False, publishedAt=None),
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


def test_decision_binds_commit_key_and_evidence_bytes(monkeypatch, tmp_path):
    monkeypatch.setattr(SHIP, 'ROOT', tmp_path)
    local = tmp_path / 'evidence.json'
    local.write_bytes(b'{"x": 1}')
    record = json.loads(SHIP.write_decision(SHA, 'v2026.12.11.1', local).read_text())
    assert record['status'] == 'go' and record['candidate_id'] == KEY and record['source_sha'] == SHA
    assert record['full_evidence_digest'] == 'sha256:' + hashlib.sha256(b'{"x": 1}').hexdigest()


def test_a_failed_full_check_stops_the_release_and_starts_nothing(monkeypatch):
    monkeypatch.setattr(SHIP.proof, 'state', lambda _repo, _sha: dict(state='failed', url='https://example.invalid/run', run_id=RUN))
    started = []
    monkeypatch.setattr(SHIP.subprocess, 'run', lambda *args, **kwargs: started.append(args))
    with pytest.raises(SHIP.ShipError, match='упал'):
        SHIP.ensure_proof('owner/repo', SHA, wait=True)
    assert started == []


def test_a_running_full_check_is_reported_when_not_waiting(monkeypatch):
    monkeypatch.setattr(SHIP.proof, 'state', lambda _repo, _sha: dict(state='running', url='https://example.invalid/run', run_id=RUN))
    with pytest.raises(SHIP.ShipError, match='ещё идёт'):
        SHIP.ensure_proof('owner/repo', SHA, wait=False)
