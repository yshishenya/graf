"""A production deploy must finish and report its result even when the operator's connection is lost (F304)."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import textwrap
import time

import pytest

ROOT = Path(__file__).resolve().parents[2]
SESSION = ROOT / 'infra/scripts/remote-deploy-session.sh'
DEPLOY = ROOT / 'infra/scripts/cd-remote.sh'
RUN_ID = '20261211T203055Z-176c8f1b55f0-4242'
MARKER = 'deploy_remote_run=finished status='


def remote_repo(tmp_path):
    repo = tmp_path / 'remote'
    subprocess.run(['git', 'init', '--quiet', str(repo)], check=True)
    return repo


def log_path(repo):
    return repo / '.git' / 'graf-deploy-logs' / f'{RUN_ID}.log'


def session(tmp_path, repo, plan, command='true', **env):
    """Run the real session script against a fake `ssh` that follows `plan`, one word per call.

    run      - execute the command it was given, like a healthy connection
    lost     - execute nothing and fail the way ssh does when the connection is gone
    dropped  - the same, with the message ssh prints for a network failure
    refused  - the server refuses the login: nothing can run until a person fixes it
    """
    calls = tmp_path / 'ssh-calls'
    calls.unlink(missing_ok=True)
    fake = tmp_path / 'bin' / 'ssh'
    fake.parent.mkdir(exist_ok=True)
    fake.write_text(textwrap.dedent(f'''\
        #!/usr/bin/env bash
        while [[ "$1" == "-o" ]]; do shift 2; done
        shift                                   # the host
        count=$(( $(cat "{calls}" 2>/dev/null || echo 0) + 1 ))
        echo "$count" > "{calls}"
        step="$(sed -n "${{count}}p" "{tmp_path}/plan")"
        if [[ "${{step:-run}}" == "lost" ]]; then exit 255; fi
        if [[ "$step" == "dropped" ]]; then echo "ssh: connect to host server.invalid port 22: Operation timed out" >&2; exit 255; fi
        if [[ "$step" == "refused" ]]; then echo "operator@server.invalid: Permission denied (publickey)." >&2; exit 255; fi
        exec bash -c "$1"
    '''))
    fake.chmod(0o755)
    (tmp_path / 'plan').write_text('\n'.join(plan) + '\n')
    full_env = dict(os.environ, PATH=f'{fake.parent}:{os.environ["PATH"]}')
    full_env.update(GRAF_DEPLOY_RECONNECT_SECONDS='0', GRAF_DEPLOY_FOLLOW_SECONDS='0')
    full_env.update(env)
    result = subprocess.run(['bash', str(SESSION), 'server.invalid', str(repo), RUN_ID, command],
                            env=full_env, text=True, capture_output=True, timeout=60)
    return result, int(calls.read_text()) if calls.exists() else 0


def finished_log(repo, status, body='deploy_result=pass\n'):
    path = log_path(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'{body}\n{MARKER}{status}\n')         # the marker always starts on its own line


def test_a_healthy_connection_returns_the_remote_output_and_status(tmp_path):
    repo = remote_repo(tmp_path)
    result, calls = session(tmp_path, repo, ['run'], command='echo deploy_result=blocked; exit 1')
    assert (result.returncode, result.stdout, calls) == (1, 'deploy_result=blocked\n', 1)
    result, calls = session(tmp_path, repo, ['run'], command='echo deploy_result=pass')
    assert (result.returncode, result.stdout) == (0, 'deploy_result=pass\n')


def test_a_lost_connection_is_reattached_and_the_real_result_is_returned(tmp_path):
    repo = remote_repo(tmp_path)
    finished_log(repo, 0)                       # the detached run finished on the server meanwhile
    result, calls = session(tmp_path, repo, ['lost', 'lost', 'run'])
    assert result.returncode == 0, result.stdout
    assert result.stdout.splitlines() == ['deploy_connection=lost', 'deploy_connection=restored reconnects=2',
                                          'deploy_result=pass', '', f'{MARKER}0']
    assert calls == 3


def test_a_failed_run_stays_failed_after_reattaching(tmp_path):
    repo = remote_repo(tmp_path)
    finished_log(repo, 1, 'deploy_result=blocked\nreason=staged_rollout_failed\n')
    result, _calls = session(tmp_path, repo, ['lost', 'run'])
    assert result.returncode == 1
    assert 'reason=staged_rollout_failed' in result.stdout and 'deploy_result=pass' not in result.stdout


def test_a_connection_lost_before_the_run_began_is_reported_as_not_started(tmp_path):
    repo = remote_repo(tmp_path)
    result, _calls = session(tmp_path, repo, ['lost', 'run'])
    assert result.returncode == 1
    assert result.stdout.splitlines()[-2:] == ['deploy_result=blocked', 'reason=deploy_connection_lost_before_start']


def test_an_unreadable_result_is_never_reported_as_a_pass(tmp_path):
    repo = remote_repo(tmp_path)
    log_path(repo).parent.mkdir(parents=True)
    log_path(repo).write_text('deploy_result=pass\n')          # no end marker: the run did not finish
    result, calls = session(tmp_path, repo, ['lost'], GRAF_DEPLOY_RECONNECTS='2')
    assert result.returncode == 1 and calls == 3
    assert result.stdout.splitlines() == ['deploy_connection=lost', 'deploy_result=blocked',
                                          'reason=deploy_connection_lost_result_unknown',
                                          f'deploy_remote_log=graf-deploy-logs/{RUN_ID}.log']


def test_a_refused_login_is_reported_at_once_with_what_ssh_said(tmp_path):
    repo = remote_repo(tmp_path)
    result, calls = session(tmp_path, repo, ['refused'])
    assert result.returncode == 1 and calls == 1          # waiting cannot fix a refused login
    assert result.stdout.splitlines() == ['deploy_connection=lost', 'operator@server.invalid: Permission denied (publickey).',
                                          'deploy_result=blocked', 'reason=deploy_connection_refused']


def test_the_reason_the_connection_failed_is_shown_to_the_operator(tmp_path):
    repo = remote_repo(tmp_path)
    result, calls = session(tmp_path, repo, ['dropped', 'dropped', 'dropped'], GRAF_DEPLOY_RECONNECTS='2')
    lines = result.stdout.splitlines()
    assert result.returncode == 1 and calls == 3
    assert lines[:2] == ['deploy_connection=lost', 'ssh: connect to host server.invalid port 22: Operation timed out']
    assert lines[-4:] == ['deploy_result=blocked', 'reason=deploy_connection_lost_result_unknown',
                          f'deploy_remote_log=graf-deploy-logs/{RUN_ID}.log',
                          'deploy_connection_error=ssh: connect to host server.invalid port 22: Operation timed out']


def unfinished_log(repo, pid):
    log_path(repo).parent.mkdir(parents=True)
    log_path(repo).write_text('deploy_stage=api\ndeploy_result=pass')     # stopped mid-line, no end marker
    log_path(repo).with_suffix('.pid').write_text(f'{pid}\n')


def test_a_run_that_is_gone_without_a_result_is_reported_without_a_long_wait(tmp_path):
    repo = remote_repo(tmp_path)
    ended = subprocess.Popen(['true'])
    ended.wait()
    unfinished_log(repo, ended.pid)             # e.g. the server rebooted in the middle of the deploy
    result, calls = session(tmp_path, repo, ['lost', 'run'])
    assert result.returncode == 1 and calls == 2
    assert result.stdout.splitlines() == ['deploy_connection=lost', 'deploy_stage=api', 'deploy_result=pass',
                                          'deploy_result=blocked', 'reason=deploy_run_ended_without_result',
                                          f'deploy_remote_log=graf-deploy-logs/{RUN_ID}.log']


def test_a_run_that_is_still_going_is_waited_for_and_the_wait_has_an_end(tmp_path):
    repo = remote_repo(tmp_path)
    unfinished_log(repo, os.getpid())           # the run is alive: its result is simply not there yet
    result, calls = session(tmp_path, repo, ['lost'], GRAF_DEPLOY_RECONNECTS='2')
    assert result.returncode == 1 and calls == 3
    assert 'reason=deploy_connection_lost_result_unknown' in result.stdout
    # The total wait is limited too, however many reconnects are allowed.
    result, calls = session(tmp_path, repo, ['lost'] * 9, GRAF_DEPLOY_RECONNECTS='1000', GRAF_DEPLOY_WAIT_SECONDS='0',
                            GRAF_DEPLOY_RECONNECT_SECONDS='2')
    assert result.returncode == 1 and calls == 2
    assert 'reason=deploy_connection_lost_result_unknown' in result.stdout


@pytest.mark.parametrize('run_id', ['', 'a b', '../x', 'x;rm'])
def test_a_run_id_that_could_leave_the_log_directory_is_refused(tmp_path, run_id):
    result = subprocess.run(['bash', str(SESSION), 'server.invalid', str(tmp_path), run_id, 'true'],
                            text=True, capture_output=True)
    assert result.returncode == 1 and 'reason=invalid_deploy_run_id' in result.stdout


def test_the_deploy_script_uses_the_session_only_for_the_production_run():
    text = DEPLOY.read_text()
    assert 'GRAF_DEPLOY_RUN_ID=$deploy_run_id bash' in text
    execute, other = text.split('if [[ "$MODE" == "execute" ]]; then\n  # The deploy runs detached')[1].split('\nelse\n', 1)
    # The script has changed into the repository root by then, whatever directory it was started from.
    assert 'bash infra/scripts/remote-deploy-session.sh' in execute and 'BASH_SOURCE' not in execute
    assert text.index('cd "$(dirname "$0")/../.."') < text.index('bash infra/scripts/remote-deploy-session.sh')
    # Every remote call has keepalives: a dead connection must not hang a release without end.
    assert 'ssh -o ServerAliveInterval=30 -o ServerAliveCountMax=10 "$REMOTE_HOST"' in other.split('\nfi\n', 1)[0]
    assert 'ssh "$REMOTE_HOST"' not in text


def prologue(body):
    """The real start of the remote script from cd-remote.sh, followed by a stand-in for the deploy."""
    text = DEPLOY.read_text()
    start = text.index("remote_script=$(cat <<'SH'\n") + len("remote_script=$(cat <<'SH'\n")
    end = text.index('# --- end of the detached-run prologue ---')
    return text[start:end] + body


needs_linux = pytest.mark.skipif(shutil.which('setsid') is None, reason='the detached run needs setsid (Linux server)')


def run_remote(tmp_path, body, *, mode='execute', run_id=RUN_ID, **kwargs):
    repo = tmp_path / 'remote'
    if not repo.exists():
        remote_repo(tmp_path)
    script = tmp_path / 'deploy.sh'
    script.write_text(prologue(body))
    env = dict(os.environ, GRAF_DEPLOY_RUN_ID=run_id)
    env.pop('GRAF_DEPLOY_DETACHED', None)
    command = ['bash', str(script), 'master', 'a' * 40, 'rc-sha-x', 'd1', 'd2', mode, '']
    return repo, subprocess.Popen(command, cwd=repo, env=env, text=True, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, **kwargs)


@needs_linux
def test_the_production_run_is_detached_and_its_output_and_status_come_back(tmp_path):
    repo, process = run_remote(tmp_path, 'echo "mode=$6 detached=$GRAF_DEPLOY_DETACHED"\necho deploy_result=blocked\nexit 7\n')
    output, _ = process.communicate(timeout=30)
    assert process.returncode == 7
    assert output.splitlines() == ['mode=execute detached=1', 'deploy_result=blocked', '', f'{MARKER}7']
    log = log_path(repo)
    assert log.read_text() == output
    pid = int(log.with_suffix('.pid').read_text())           # lets a reconnected operator see the run is over
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert stat.S_IMODE(log.stat().st_mode) == 0o600 and stat.S_IMODE(log.parent.stat().st_mode) == 0o700
    # the same run id is never used twice: a second run could not be told from the first
    _repo, again = run_remote(tmp_path, 'echo never\n')
    output, _ = again.communicate(timeout=30)
    assert again.returncode == 1 and 'reason=deploy_run_id_reused' in output and 'never' not in output


@needs_linux
def test_a_hangup_of_the_operator_session_does_not_stop_the_deploy(tmp_path):
    repo, process = run_remote(tmp_path, 'sleep 3\necho deploy_result=pass\n', start_new_session=True)
    time.sleep(1)
    os.killpg(process.pid, signal.SIGHUP)        # what sshd does to the session when the connection is gone
    process.wait(timeout=10)
    assert process.returncode != 0               # the operator's side is gone
    deadline = time.time() + 20
    while time.time() < deadline and MARKER not in (log_path(repo).read_text() if log_path(repo).exists() else ''):
        time.sleep(0.2)
    assert log_path(repo).read_text() == f'deploy_result=pass\n\n{MARKER}0\n'


@needs_linux
def test_other_modes_and_bad_run_ids_do_not_start_a_detached_run(tmp_path):
    repo, process = run_remote(tmp_path, 'echo "plain detached=${GRAF_DEPLOY_DETACHED:-0}"\n', mode='prepare-images')
    output, _ = process.communicate(timeout=30)
    assert (process.returncode, output) == (0, 'plain detached=0\n') and not log_path(repo).exists()
    _repo, process = run_remote(tmp_path, 'echo never\n', run_id='../escape')
    output, _ = process.communicate(timeout=30)
    assert process.returncode == 1 and 'reason=invalid_deploy_run_id' in output and 'never' not in output


@needs_linux
def test_the_end_marker_is_found_even_when_the_run_stopped_in_the_middle_of_a_line(tmp_path):
    repo, process = run_remote(tmp_path, 'printf "partial line"\nexit 3\n')
    output, _ = process.communicate(timeout=30)
    assert process.returncode == 3 and output.splitlines() == ['partial line', f'{MARKER}3']
    result, _calls = session(tmp_path, repo, ['lost', 'run'])
    assert result.returncode == 3 and 'deploy_connection=restored' in result.stdout


@needs_linux
def test_old_logs_are_removed_by_age_and_never_the_log_of_a_recent_run(tmp_path):
    repo = remote_repo(tmp_path)
    logs = log_path(repo).parent
    logs.mkdir(parents=True)
    old, recent = logs / 'old.log', logs / 'recent.log'
    for index in range(40):                     # many recent attempts must not push a running deploy's log out
        (logs / f'attempt-{index}.log').write_text('x')
    old.write_text('x')
    recent.write_text('x')
    long_ago = time.time() - 40 * 24 * 3600
    os.utime(old, (long_ago, long_ago))
    _repo, process = run_remote(tmp_path, 'echo deploy_result=pass\n')
    process.communicate(timeout=30)
    assert process.returncode == 0 and not old.exists() and recent.exists()
    assert len(list(logs.glob('attempt-*.log'))) == 40


def test_the_whole_remote_script_reaches_the_server_even_with_the_old_macos_bash(tmp_path):
    """bash 3.2 ends `$(cat <<'SH' ...)` at an unbalanced `)`, e.g. in a `case` pattern.

    The rest of the script would then run on the operator's machine instead of the server.
    """
    text = DEPLOY.read_text()
    start = text.index("remote_script=$(cat <<'SH'\n")
    end = text.index('\nSH\n)\n', start) + len('\nSH\n)\n')
    body = text[start + len("remote_script=$(cat <<'SH'\n"):end - len('\nSH\n)\n')]
    probe = tmp_path / 'probe.sh'
    probe.write_text(text[start:end] + 'printf "%s" "$remote_script"\n')
    shell = '/bin/bash' if Path('/bin/bash').exists() else 'bash'
    result = subprocess.run([shell, str(probe)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    # bash 3.2 also joins backslash-continued lines there; that changes nothing for the shell.
    joined = '\\\n'
    assert result.stdout.replace(joined, '') == body.replace(joined, '')
