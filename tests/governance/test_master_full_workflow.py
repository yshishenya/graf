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
    (job,) = workflow()['jobs'].values()
    (only,) = job['steps']
    return only


def run_step(tmp_path, tip):
    """Run the real step script against a fake `gh` and return its output and calls."""
    calls = tmp_path / 'calls.log'
    fake = tmp_path / 'gh'
    fake.write_text(textwrap.dedent(f'''\
        #!/usr/bin/env bash
        printf '%s\\n' "$*" >> "{calls}"
        if [[ "$1" == "api" ]]; then printf '%s\\n' "{tip}"; fi
    '''))
    fake.chmod(0o755)
    env = dict(os.environ, PATH=f'{tmp_path}:{os.environ["PATH"]}', PUSHED_SHA=SHA,
               GITHUB_REPOSITORY='owner/repo', GH_TOKEN='x')
    result = subprocess.run(['bash', '-c', step()['run']], env=env, text=True, capture_output=True)
    return result, calls.read_text().splitlines() if calls.exists() else []


def test_only_master_pushes_start_it_and_it_runs_no_repository_code():
    data = workflow()
    assert data['on'] == {'push': {'branches': ['master']}}
    assert data['permissions'] == {'contents': 'read', 'actions': 'write'}
    assert 'uses' not in step()
    assert 'checkout' not in WORKFLOW.read_text().split('jobs:', 1)[1]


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


def test_the_key_is_accepted_by_release_full():
    reserve = (ROOT / '.github/workflows/release-full.yml').read_text()
    pattern = re.search(r'\[\[ "\$CANDIDATE_ID" =~ \^(.+?)\$ \]\]', reserve).group(1)
    assert re.fullmatch(pattern, f'rc-sha-{SHA}')
    # The same key must be usable as the image-attempt identity on the server.
    images = (ROOT / 'infra/scripts/release-images.py').read_text()
    image_pattern = re.search(r'CANDIDATE_ID = re\.compile\(r"(.+?)"\)', images).group(1)
    assert re.fullmatch(image_pattern, f'rc-sha-{SHA}')
