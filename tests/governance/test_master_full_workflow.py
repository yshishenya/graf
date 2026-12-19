from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import textwrap

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / '.github/workflows/master-full.yml'
SHA = 'a' * 40


def workflow():
    return yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)


def step():
    (only,) = workflow()['jobs']['dispatch']['steps']
    return only


def run_step(tmp_path, tip, *, existing_ci=0, existing_lock=0):
    """Run the real step script against a fake `gh` and return its output and calls."""
    calls = tmp_path / 'calls.log'
    fake = tmp_path / 'gh'
    fake.write_text(textwrap.dedent(f'''\
        #!/usr/bin/env bash
        printf '%s\\n' "$*" >> "{calls}"
        if [[ "$1" == "api" && "$2" == *"/git/ref/heads/master" ]]; then
          printf '%s\\n' "{tip}"
        elif [[ "$1" == "api" && "$2" == *"graf-full-ci-rc-sha-"* ]]; then
          printf '%s\\n' "{existing_ci}"
        elif [[ "$1" == "api" && "$2" == *"graf-full-lock-rc-sha-"* ]]; then
          printf '%s\\n' "{existing_lock}"
        fi
    '''))
    fake.chmod(0o755)
    output = tmp_path / 'github-output'
    output.write_text('')
    env = dict(os.environ, PATH=f'{tmp_path}:{os.environ["PATH"]}', PUSHED_SHA=SHA,
               GITHUB_REPOSITORY='owner/repo', GH_TOKEN='x', GITHUB_OUTPUT=str(output))
    result = subprocess.run(['bash', '-c', step()['run']], env=env, text=True, capture_output=True)
    result.outputs = output.read_text().splitlines()
    return result, calls.read_text().splitlines() if calls.exists() else []


def test_only_manual_or_nightly_schedule_starts_it_and_it_runs_no_repository_code():
    data = workflow()
    assert data['on'] == {'workflow_dispatch': '', 'schedule': [{'cron': '0 2 * * *'}]}
    assert data['permissions'] == {'contents': 'read', 'actions': 'write'}
    assert 'uses' not in step()
    dispatch = WORKFLOW.read_text().split('  dispatch:', 1)[1].split('\n  watch:', 1)[0]
    assert 'checkout' not in dispatch


def test_the_workflow_follows_the_full_check_only_when_it_started_one(tmp_path):
    jobs = workflow()['jobs']
    assert set(jobs) == {'dispatch', 'watch'}
    assert jobs['dispatch']['outputs'] == {'dispatched': '${{ steps.dispatch.outputs.dispatched }}'}
    watch = jobs['watch']
    assert watch['needs'] == 'dispatch' and watch['if'] == "needs.dispatch.outputs.dispatched == 'true'"
    assert 'scripts/release_sha_proof.py watch --sha "$PUSHED_SHA"' in watch['steps'][-1]['run']
    # The watch must outlast every allowed attempt of the full check, or it would end red while a retry still runs.
    full = yaml.load((ROOT / '.github/workflows/release-full.yml').read_text(), Loader=yaml.BaseLoader)['jobs']
    longest = max(int(job['timeout-minutes']) for job in full.values())
    assert all('timeout-minutes' in job for job in full.values())
    attempts = int(re.search(r'^MAX_RUN_ATTEMPTS = (\d+)$', (ROOT / 'scripts/release_sha_proof.py').read_text(), re.M).group(1))
    assert attempts * longest + 60 <= int(watch['timeout-minutes']) <= 360
    started, _calls = run_step(tmp_path, SHA)
    assert started.outputs == ['dispatched=true']
    (tmp_path / 'calls.log').unlink()
    skipped, _calls = run_step(tmp_path, 'b' * 40)
    assert skipped.outputs == []


def test_the_full_check_is_keyed_by_the_commit(tmp_path):
    result, calls = run_step(tmp_path, SHA)
    assert result.returncode == 0, result.stderr
    assert f'master_full=dispatched candidate_id=rc-sha-{SHA}' in result.stdout
    dispatch = [line for line in calls if line.startswith('workflow run')]
    assert dispatch == [
        f'workflow run release-full.yml --repo owner/repo --ref master '
        f'-f candidate_id=rc-sha-{SHA} -f requested_sha={SHA}'
    ]


def test_a_superseded_push_starts_nothing(tmp_path):
    result, calls = run_step(tmp_path, 'b' * 40)
    assert result.returncode == 0, result.stderr
    assert 'master_full=superseded' in result.stdout
    assert not [line for line in calls if line.startswith('workflow run')]


def test_already_verified_or_reserved_sha_does_not_dispatch_duplicate(tmp_path):
    verified, calls_verified = run_step(tmp_path, SHA, existing_ci=1)
    assert verified.returncode == 0, verified.stderr
    assert f'master_full=already_verified candidate_id=rc-sha-{SHA}' in verified.stdout
    assert verified.outputs == []
    assert not [line for line in calls_verified if line.startswith('workflow run')]

    (tmp_path / 'calls.log').unlink()
    running, calls_running = run_step(tmp_path, SHA, existing_lock=1)
    assert running.returncode == 0, running.stderr
    assert f'master_full=reused_existing candidate_id=rc-sha-{SHA}' in running.stdout
    assert running.outputs == ['dispatched=true']
    assert not [line for line in calls_running if line.startswith('workflow run')]


def test_the_key_is_accepted_by_release_full():
    reserve = (ROOT / '.github/workflows/release-full.yml').read_text()
    pattern = re.search(r'\[\[ "\$CANDIDATE_ID" =~ \^(.+?)\$ \]\]', reserve).group(1)
    assert re.fullmatch(pattern, f'rc-sha-{SHA}')
    # The same key must be usable as the image-attempt identity on the server.
    images = (ROOT / 'infra/scripts/release-images.py').read_text()
    image_pattern = re.search(r'CANDIDATE_ID = re\.compile\(r"(.+?)"\)', images).group(1)
    assert re.fullmatch(image_pattern, f'rc-sha-{SHA}')
