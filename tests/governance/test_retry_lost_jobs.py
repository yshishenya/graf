"""Jobs GitHub never ran are started again; a real failure never is (F304)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('retry_lost_jobs', ROOT / 'scripts' / 'retry_lost_jobs.py')
MODULE = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MODULE)

NOTE = 'The job was not acquired by Runner of type hosted even after multiple attempts'
SCOPE = dict(id=1, name='Determine native scope', conclusion='success', steps=[{}], runner_name='r',
             started_at='2026-12-11T20:13:00Z', completed_at='2026-12-11T20:13:20Z')
LOST = dict(id=2, name='Swift build and tests', conclusion='cancelled', steps=[], runner_name='',
            started_at='2026-12-11T20:13:25Z', completed_at='2026-12-11T20:28:30Z')
GATE = dict(id=3, name='macos-pr', conclusion='failure', steps=[{}], runner_name='r',
            started_at='2026-12-11T20:28:35Z', completed_at='2026-12-11T20:28:40Z')


def github(monkeypatch, jobs, *, notes=None, run=None, rerun_fails=False, after_rerun=None):
    """Answer the read calls with the given run and record every rerun request.

    `rerun_fails` makes the rerun command fail; `after_rerun` is what the run looks like afterwards.
    """
    run = dict(dict(name='macos-pr', status='completed', conclusion='failure', run_attempt=1), **(run or {}))
    notes = {2: [NOTE]} if notes is None else notes
    reruns, reads = [], []

    def rerun_request(command, **_kwargs):
        assert command[0] == 'gh'
        reruns.append(command[1:])
        if rerun_fails:
            raise MODULE.subprocess.CalledProcessError(1, command)
        return b''

    def gh(args):
        assert args[0] == 'api'                     # the rerun request never goes through the repeating reader
        endpoint = args[1]
        if endpoint.endswith('/actions/runs/77'):
            reads.append(endpoint)
            after = len(reads) > 1 and after_rerun is not None      # the first read is the decision itself
            return json.dumps(dict(run, **(after_rerun if after else {}))).encode()
        if '/attempts/' in endpoint:
            assert endpoint.endswith(f"/attempts/{run['run_attempt']}/jobs?per_page=100")
            return json.dumps(dict(jobs=jobs)).encode()
        job_id = int(endpoint.split('/check-runs/')[1].split('/')[0])
        return json.dumps([dict(message=message) for message in notes.get(job_id, [])]).encode()

    monkeypatch.setattr(MODULE, 'gh', gh)
    monkeypatch.setattr(MODULE.subprocess, 'check_output', rerun_request)
    monkeypatch.setattr(MODULE.time, 'sleep', lambda _seconds: None)
    monkeypatch.setattr('sys.argv', ['retry_lost_jobs.py', '--run-id', '77', '--repository', 'owner/repo'])
    return reruns


def test_a_job_that_never_got_a_runner_is_started_again(monkeypatch, capsys):
    reruns = github(monkeypatch, [SCOPE, LOST, GATE])
    assert MODULE.main() == 0
    assert reruns == [['run', 'rerun', '77', '--repo', 'owner/repo', '--failed']]
    assert 'ci_retry=started reason=runner_not_acquired run=77 attempt=2' in capsys.readouterr().out


@pytest.mark.parametrize('jobs, kwargs, reason', [
    # a job ran and failed beside the lost one: that is a real result
    ([SCOPE, LOST, dict(GATE, name='tests', started_at='2026-12-11T20:13:25Z')], {}, 'real_failure'),
    # a test job that started after the lost one ended is still a real result, not a summary
    ([SCOPE, LOST, dict(GATE, name='tests')], {}, 'real_failure'),
    ([SCOPE, LOST, GATE, dict(GATE, id=4, name='Windows x64 diagnostic tests')], {}, 'real_failure'),
    # the summary job is known by the workflow's own name; without that name nothing is assumed
    ([SCOPE, LOST, GATE], dict(run=dict(name='governance-fast')), 'real_failure'),
    ([SCOPE, LOST, GATE], dict(run=dict(name=None)), 'real_failure'),
    # the summary job itself failed before the loss: it did not fail because of it
    ([SCOPE, LOST, dict(GATE, started_at='2026-12-11T20:13:25Z')], {}, 'real_failure'),
    # the job ran and failed
    ([SCOPE, dict(LOST, conclusion='failure', steps=[{}], runner_name='r'), GATE], {}, 'no_lost_job'),
    # cancelled while running
    ([SCOPE, dict(LOST, steps=[{}], runner_name='r'), GATE], {}, 'no_lost_job'),
    # cancelled by a person or replaced by a newer push: GitHub's runner message is absent
    ([SCOPE, LOST, GATE], dict(notes={2: ['The operation was canceled.']}), 'no_lost_job'),
    ([SCOPE, LOST, GATE], dict(notes={2: ['Canceling since a higher priority waiting request exists']}), 'no_lost_job'),
    ([SCOPE, LOST, GATE], dict(notes={}), 'no_lost_job'),
    ([SCOPE, LOST, GATE], dict(run=dict(run_attempt=MODULE.MAX_RUN_ATTEMPTS)), 'retry_limit'),
    ([SCOPE, LOST, GATE], dict(run=dict(status='in_progress', conclusion=None)), 'not_completed'),
    ([SCOPE, LOST, GATE], dict(run=dict(conclusion='success')), 'not_failed'),
    ([SCOPE], {}, 'nothing_failed'),
])
def test_anything_else_is_never_started_again(monkeypatch, capsys, jobs, kwargs, reason):
    reruns = github(monkeypatch, jobs, **kwargs)
    assert MODULE.main() == 0
    assert reruns == []
    assert f'ci_retry=declined reason={reason} run=77' in capsys.readouterr().out


def test_explain_only_reports_without_starting_anything(monkeypatch, capsys):
    reruns = github(monkeypatch, [SCOPE, LOST, GATE])
    monkeypatch.setattr('sys.argv', ['retry_lost_jobs.py', '--run-id', '77', '--repository', 'owner/repo', '--explain-only'])
    assert MODULE.main() == 0
    assert reruns == [] and 'ci_retry=allowed' in capsys.readouterr().out


def test_the_workflow_reacts_to_pull_request_checks_and_runs_only_master_code():
    text = (ROOT / '.github/workflows/ci-retry.yml').read_text()
    data = yaml.load(text, Loader=yaml.BaseLoader)
    assert data['on'] == {'workflow_run': {'workflows': ['governance-fast', 'macos-pr', 'windows-pr'], 'types': ['completed']}}
    assert data['permissions'] == {'contents': 'read', 'actions': 'write'}
    (job,) = data['jobs'].values()
    assert job['if'] == "github.event.workflow_run.conclusion == 'failure'"      # a replaced run starts nothing
    checkout, retry = job['steps']
    assert checkout['with'] == {'ref': '${{ github.event.repository.default_branch }}', 'persist-credentials': 'false'}
    assert retry['env']['RUN_ID'] == '${{ github.event.workflow_run.id }}'
    assert 'scripts/retry_lost_jobs.py --run-id "$RUN_ID"' in retry['run']
    # nothing from the pull request reaches a shell: only the numeric run id is used
    assert 'head_branch' not in text and 'head_sha' not in text and 'pull_requests' not in text
    for name in data['on']['workflow_run']['workflows']:
        assert (ROOT / f'.github/workflows/{name}.yml').read_text().startswith(f'name: {name}\n')


def test_a_rerun_request_whose_answer_was_lost_is_never_sent_twice(monkeypatch, capsys):
    # GitHub accepted the request although the command failed: the new attempt is found by reading the run.
    reruns = github(monkeypatch, [SCOPE, LOST, GATE], rerun_fails=True,
                    after_rerun=dict(run_attempt=2, status='queued', conclusion=None))
    assert MODULE.main() == 0
    assert len(reruns) == 1 and 'ci_retry=started' in capsys.readouterr().out
    # GitHub did not accept it: still one request, and the outcome is reported as not confirmed.
    reruns = github(monkeypatch, [SCOPE, LOST, GATE], rerun_fails=True)
    assert MODULE.main() == 0
    assert len(reruns) == 1 and 'ci_retry=declined reason=rerun_not_confirmed run=77' in capsys.readouterr().out


def test_a_lost_job_alone_needs_no_summary_job(monkeypatch, capsys):
    reruns = github(monkeypatch, [SCOPE, LOST], run=dict(name='windows-pr'))
    assert MODULE.main() == 0
    assert len(reruns) == 1 and 'ci_retry=started' in capsys.readouterr().out


def test_every_watched_workflow_names_its_summary_job_like_itself_or_has_none():
    """The retry trusts only a failed job named like the workflow, so that name must be a summary job."""
    for name in ('governance-fast', 'macos-pr', 'windows-pr'):
        jobs = yaml.load((ROOT / f'.github/workflows/{name}.yml').read_text(), Loader=yaml.BaseLoader)['jobs']
        same = [job for key, job in jobs.items() if job.get('name', key) == name]
        for job in same:
            assert job.get('needs'), f'{name}: the job named like the workflow must only sum up other jobs'
            assert 'always()' in job.get('if', ''), f'{name}: a summary job reports even when a job before it failed'
